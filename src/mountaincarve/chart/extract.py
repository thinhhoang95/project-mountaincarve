"""Transition-preserving Phase 2 chart extraction and replay-gated pruning (plan §4.2).

Records ordered 3D cell transitions (including vertical transitions and
incoming-to-outgoing turn triples) from converged Phase 1 trajectories so that
crossing flows are never fused into invented junctions. Simplifies branches
via Ramer-Douglas-Peucker + optional RF circular-arc fitting under prototype
simulation assumptions, and applies replay-gated pruning before deleting rare
branches.
"""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field

import numpy as np
from numpy.typing import NDArray

from mountaincarve.env import ArrivalWave, TmaEnvironment, Trajectory4D
from mountaincarve.grid import Grid3D
from mountaincarve.inner.simulator import StrangetideSimulator, WaypointNode, min_turn_radius_nm
from mountaincarve.outer.phase1 import Phase1Result

Cell3D = tuple[int, int, int]  # (k, j, i)

# Prototype simulation assumptions (plan §4.2; provisional placeholders)
PROTO_MIN_LEG_NM = 2.5
PROTO_MIN_FINAL_NM = 4.0


@dataclass
class TransitionGraph:
    """Ordered 3D cell transition counts and turn-triple counts from Phase 1 trajectories."""

    edge_counts: Counter[tuple[Cell3D, Cell3D]] = field(default_factory=Counter)
    turn_counts: Counter[tuple[Cell3D, Cell3D, Cell3D]] = field(default_factory=Counter)
    cell_visits: Counter[Cell3D] = field(default_factory=Counter)

    def add_trajectory(self, xyz: NDArray[np.float64], grid: Grid3D) -> list[Cell3D]:
        """Record ordered unique consecutive 3D cell visits and turn triples."""
        idx = grid.cell_index(xyz[:, 0], xyz[:, 1], xyz[:, 2])
        seq: list[Cell3D] = []
        for row in idx:
            if row[0] < 0:
                continue
            cell = (int(row[0]), int(row[1]), int(row[2]))
            if not seq or seq[-1] != cell:
                seq.append(cell)
        for c in seq:
            self.cell_visits[c] += 1
        for a, b in zip(seq, seq[1:], strict=False):
            self.edge_counts[(a, b)] += 1
        for a, b, c in zip(seq, seq[1:], seq[2:], strict=False):
            self.turn_counts[(a, b, c)] += 1
        return seq

    def allows_turn(self, prev_cell: Cell3D, curr_cell: Cell3D, next_cell: Cell3D) -> bool:
        """True iff at least one observed trajectory executed the turn ``prev -> curr -> next``."""
        return self.turn_counts.get((prev_cell, curr_cell, next_cell), 0) > 0


@dataclass(frozen=True)
class ChartBranch:
    """One discrete arrival route branch (IF -> TF/RF legs -> JOIN -> FAF)."""

    branch_id: str
    entry_fix: str
    nodes: tuple[WaypointNode, ...]
    support_count: int = 1
    wave_ids: tuple[str, ...] = ()
    median_delay_s: float = 0.0

    @property
    def n_legs(self) -> int:
        return max(0, len(self.nodes) - 1)


@dataclass(frozen=True)
class PruningDecision:
    """Log of one replay-gated pruning evaluation (plan §4.2)."""

    branch_id: str
    entry_fix: str
    support_count: int
    affected_waves: tuple[str, ...]
    pruned: bool
    reason: str


@dataclass(frozen=True)
class ProcedureChart:
    """Extracted (or hand-designed) discrete TMA arrival procedure chart."""

    name: str
    branches: tuple[ChartBranch, ...]
    transition_graph: TransitionGraph | None = None
    pruning_log: tuple[PruningDecision, ...] = ()

    def branches_for(self, entry_fix: str) -> list[ChartBranch]:
        return [b for b in self.branches if b.entry_fix == entry_fix]

    @property
    def branch_count(self) -> int:
        return len(self.branches)

    def without_branch(self, branch_id: str) -> ProcedureChart:
        return ProcedureChart(
            name=self.name,
            branches=tuple(b for b in self.branches if b.branch_id != branch_id),
            transition_graph=self.transition_graph,
            pruning_log=self.pruning_log,
        )


def _rdp_2d(pts: NDArray[np.float64], eps: float) -> NDArray[np.float64]:
    """Ramer-Douglas-Peucker polyline simplification on ``(n, 2)`` points."""
    if len(pts) <= 2:
        return pts
    start, end = pts[0], pts[-1]
    vec = end - start
    seg_len = float(np.hypot(vec[0], vec[1]))
    if seg_len < 1e-9:
        dists = np.hypot(pts[1:-1, 0] - start[0], pts[1:-1, 1] - start[1])
    else:
        rel = pts[1:-1] - start
        dists = np.abs(rel[:, 0] * vec[1] - rel[:, 1] * vec[0]) / seg_len
    max_i = int(np.argmax(dists))
    if float(dists[max_i]) > eps:
        left = _rdp_2d(pts[: max_i + 2], eps)
        right = _rdp_2d(pts[max_i + 1 :], eps)
        return np.vstack([left[:-1], right])
    return np.vstack([start, end])


def _resample_polyline(xy: NDArray[np.float64], n_pts: int = 25) -> NDArray[np.float64]:
    if len(xy) < 2:
        return np.repeat(xy[:1], n_pts, axis=0)
    seg = np.diff(xy, axis=0)
    cum = np.r_[0.0, np.cumsum(np.hypot(seg[:, 0], seg[:, 1]))]
    total = max(cum[-1], 1e-6)
    s_grid = np.linspace(0.0, total, n_pts)
    return np.column_stack([np.interp(s_grid, cum, xy[:, 0]), np.interp(s_grid, cum, xy[:, 1])])


def _enforce_min_leg_length(pts: NDArray[np.float64], min_leg_nm: float) -> NDArray[np.float64]:
    if len(pts) <= 2:
        return pts
    kept = [pts[0]]
    for p in pts[1:-1]:
        if float(np.hypot(p[0] - kept[-1][0], p[1] - kept[-1][1])) >= min_leg_nm:
            kept.append(p)
    # Keep final point, dropping previous if too close
    while len(kept) > 1 and float(np.hypot(pts[-1, 0] - kept[-1][0], pts[-1, 1] - kept[-1][1])) < min_leg_nm:
        kept.pop()
    kept.append(pts[-1])
    return np.asarray(kept, dtype=float)


def _polyline_to_chart_nodes(
    xy: NDArray[np.float64],
    *,
    rdp_eps_nm: float = 1.8,
    min_leg_nm: float = PROTO_MIN_LEG_NM,
    min_final_nm: float = PROTO_MIN_FINAL_NM,
    branch_prefix: str = "B",
    fit_rf: bool = True,
) -> tuple[WaypointNode, ...]:
    """Simplify a centerline polyline into Strangetide ``IF``/``TF``(/``RF``) nodes + stabilized final."""
    # Separate upstream portion from the final approach segment (x >= -min_final_nm, |y| < 1.0)
    upstream_mask = (xy[:, 0] < -min_final_nm - 0.5) | (np.abs(xy[:, 1]) > 1.2)
    up_pts = xy[upstream_mask]
    if len(up_pts) < 2:
        up_pts = xy[: max(2, len(xy) - 1)]

    simp = _rdp_2d(up_pts, eps=rdp_eps_nm)
    simp = _enforce_min_leg_length(simp, min_leg_nm)

    # Ensure clean join onto (-min_final_nm, 0) -> (0, 0)
    join_pt = np.array([-min_final_nm, 0.0], dtype=float)
    faf_pt = np.array([0.0, 0.0], dtype=float)
    # Drop trailing upstream points too close to JOIN
    while len(simp) > 1 and float(np.hypot(simp[-1, 0] - join_pt[0], simp[-1, 1] - join_pt[1])) < min_leg_nm:
        simp = simp[:-1]

    nodes: list[WaypointNode] = [
        WaypointNode(float(simp[0, 0]), float(simp[0, 1]), kind="IF", ident=f"{branch_prefix}0")
    ]

    # Optional RF arc fitting at a gentle interior corner when legs are long enough
    i = 1
    while i < len(simp):
        if fit_rf and i < len(simp) - 1:
            p_prev = np.array([nodes[-1].x_nm, nodes[-1].y_nm])
            p_curr = simp[i]
            p_next = simp[i + 1]
            v1 = p_curr - p_prev
            v2 = p_next - p_curr
            l1, l2 = float(np.hypot(*v1)), float(np.hypot(*v2))
            if l1 >= 6.0 and l2 >= 6.0:
                u1, u2 = v1 / l1, v2 / l2
                dot = float(np.clip(np.dot(u1, u2), -1.0, 1.0))
                turn_rad = math.acos(dot)
                # Fit RF arc for moderate turns (25..100 deg) with radius >= R_min(220kt)
                r_min = min_turn_radius_nm(220.0, alt_ft=8_000.0)
                if math.radians(25.0) <= turn_rad <= math.radians(100.0):
                    r_arc = max(r_min * 1.25, 3.2)
                    t_dist = r_arc * math.tan(turn_rad / 2.0)
                    if t_dist < min(l1, l2) - min_leg_nm:
                        p_in = p_curr - u1 * t_dist
                        p_out = p_curr + u2 * t_dist
                        cross = float(u1[0] * u2[1] - u1[1] * u2[0])
                        turn_left = cross > 0.0
                        perp = np.array([-u1[1], u1[0]]) if turn_left else np.array([u1[1], -u1[0]])
                        center = p_in + perp * r_arc
                        nodes.append(
                            WaypointNode(float(p_in[0]), float(p_in[1]), kind="TF", ident=f"{branch_prefix}{i}A")
                        )
                        nodes.append(
                            WaypointNode(
                                float(p_out[0]),
                                float(p_out[1]),
                                kind="RF",
                                center_x_nm=float(center[0]),
                                center_y_nm=float(center[1]),
                                radius_nm=float(r_arc),
                                turn_left=turn_left,
                                ident=f"{branch_prefix}{i}R",
                            )
                        )
                        i += 1
                        continue
        nodes.append(WaypointNode(float(simp[i, 0]), float(simp[i, 1]), kind="TF", ident=f"{branch_prefix}{i}"))
        i += 1

    nodes.append(WaypointNode(float(join_pt[0]), float(join_pt[1]), kind="TF", ident="JOIN"))
    nodes.append(WaypointNode(float(faf_pt[0]), float(faf_pt[1]), kind="TF", ident="FAF"))
    return tuple(nodes)


def _cluster_stream_trajectories(
    items: list[tuple[str, Trajectory4D, float]],
    cluster_tol_nm: float = 4.5,
    max_branches_per_stream: int = 4,
) -> list[list[tuple[str, Trajectory4D, float]]]:
    """Greedy lateral-distance clustering of trajectories sharing an entry fix.

    Preserves distinct corridors (e.g. nominal trunk vs standardized bypass or
    extended downwind) without fusing separate flows.
    """
    if not items:
        return []
    resampled = [_resample_polyline(tr.xyz[:, :2], n_pts=25) for _, tr, _ in items]
    clusters: list[list[int]] = []
    centroids: list[NDArray[np.float64]] = []

    for idx, poly in enumerate(resampled):
        best_c = -1
        best_d = math.inf
        for ci, cent in enumerate(centroids):
            # Mean lateral distance across resampled points
            d = float(np.mean(np.hypot(poly[:, 0] - cent[:, 0], poly[:, 1] - cent[:, 1])))
            if d < best_d:
                best_d = d
                best_c = ci
        if best_c >= 0 and (best_d <= cluster_tol_nm or len(clusters) >= max_branches_per_stream):
            clusters[best_c].append(idx)
            # Update centroid
            centroids[best_c] = np.mean([resampled[k] for k in clusters[best_c]], axis=0)
        else:
            clusters.append([idx])
            centroids.append(poly.copy())

    # Sort clusters largest support first
    clusters.sort(key=len, reverse=True)
    return [[items[k] for k in cl] for cl in clusters]


def extract_chart(
    phase1: Phase1Result,
    env: TmaEnvironment,
    sim: StrangetideSimulator,
    *,
    name: str = "phase2_extracted",
    cluster_tol_nm: float = 4.5,
    rdp_eps_nm: float = 1.8,
    fit_rf: bool = True,
    replay_prune: bool = True,
    rare_frac: float = 0.15,
    max_degradation_frac: float = 0.10,
    turn_in_mode: str = "turn_in_node",
) -> ProcedureChart:
    """Extract a transition-preserving discrete chart from converged Phase 1 solutions."""
    tg = TransitionGraph()
    by_stream: dict[str, list[tuple[str, Trajectory4D, float]]] = defaultdict(list)
    waves_by_id = {w.wave_id: w for w in phase1.waves}

    for wid in phase1.feasible_wave_ids:
        sol = phase1.solutions[wid]
        wave = waves_by_id[wid]
        noms = sim.get_wave_nominals(wave)
        for f in wave.flights:
            tr = sol.trajectories[f.flight_id]
            tg.add_trajectory(tr.xyz, env.grid)
            delay = max(0.0, tr.faf_time_s - noms[f.flight_id].t_nom_s)
            by_stream[f.entry_fix].append((wid, tr, delay))

    branches: list[ChartBranch] = []
    for entry_fix in sorted(by_stream.keys()):
        items = by_stream[entry_fix]
        clusters = _cluster_stream_trajectories(items, cluster_tol_nm=cluster_tol_nm)
        for bi, cl in enumerate(clusters):
            # Density-weighted centerline: average resampled polyline of the cluster
            polys = [_resample_polyline(tr.xyz[:, :2], n_pts=30) for _, tr, _ in cl]
            centerline = np.mean(polys, axis=0)
            bid = f"{entry_fix}_B{bi}"
            nodes = _polyline_to_chart_nodes(
                centerline,
                rdp_eps_nm=rdp_eps_nm,
                min_leg_nm=PROTO_MIN_LEG_NM,
                min_final_nm=max(PROTO_MIN_FINAL_NM, env.faf_gate.min_stabilized_nm),
                branch_prefix=bid,
                fit_rf=fit_rf,
            )
            wids = tuple(sorted({wid for wid, _, _ in cl}))
            med_delay = float(np.median([d for _, _, d in cl]))
            branches.append(
                ChartBranch(
                    branch_id=bid,
                    entry_fix=entry_fix,
                    nodes=nodes,
                    support_count=len(cl),
                    wave_ids=wids,
                    median_delay_s=med_delay,
                )
            )

    chart = ProcedureChart(name=name, branches=tuple(branches), transition_graph=tg)

    if not replay_prune or not branches:
        return chart

    # Replay-gated pruning of rare branches (plan §4.2)
    from mountaincarve.chart.sequencer import ChartSequencerConfig, solve_wave_on_chart

    pruning_log: list[PruningDecision] = []
    stream_totals = {fix: len(items) for fix, items in by_stream.items()}
    # Test rarest branches first
    candidate_branches = sorted(chart.branches, key=lambda b: b.support_count)
    for br in candidate_branches:
        same_stream = chart.branches_for(br.entry_fix)
        if len(same_stream) <= 1:
            continue
        frac = br.support_count / max(1, stream_totals.get(br.entry_fix, 1))
        if frac >= rare_frac:
            continue

        affected = [waves_by_id[wid] for wid in br.wave_ids if wid in waves_by_id]
        if not affected:
            chart = chart.without_branch(br.branch_id)
            pruning_log.append(
                PruningDecision(br.branch_id, br.entry_fix, br.support_count, (), True, "no affected waves")
            )
            continue

        reduced = chart.without_branch(br.branch_id)
        cfg = ChartSequencerConfig(turn_in_mode=turn_in_mode, beam_width=2, cps=2)
        base_costs: list[float] = []
        red_costs: list[float] = []
        lost_feasibility = False
        for w in affected:
            s_base = solve_wave_on_chart(w, chart, env, sim, config=cfg)
            if not s_base.chart_only_feasible:
                continue
            s_red = solve_wave_on_chart(w, reduced, env, sim, config=cfg)
            if not s_red.chart_only_feasible:
                lost_feasibility = True
                break
            base_costs.append(s_base.j_ops)
            red_costs.append(s_red.j_ops)

        if lost_feasibility:
            pruning_log.append(
                PruningDecision(
                    br.branch_id,
                    br.entry_fix,
                    br.support_count,
                    br.wave_ids,
                    False,
                    "kept: removing branch causes chart-only wave infeasibility",
                )
            )
        else:
            mean_base = float(np.mean(base_costs)) if base_costs else 1.0
            mean_red = float(np.mean(red_costs)) if red_costs else 1.0
            deg = (mean_red - mean_base) / max(1.0, mean_base)
            if deg <= max_degradation_frac:
                chart = reduced
                pruning_log.append(
                    PruningDecision(
                        br.branch_id,
                        br.entry_fix,
                        br.support_count,
                        br.wave_ids,
                        True,
                        f"pruned: replay feasible with {deg * 100:+.1f}% ops cost change",
                    )
                )
            else:
                pruning_log.append(
                    PruningDecision(
                        br.branch_id,
                        br.entry_fix,
                        br.support_count,
                        br.wave_ids,
                        False,
                        f"kept: replay degraded ops cost by {deg * 100:+.1f}%",
                    )
                )

    return ProcedureChart(
        name=chart.name,
        branches=chart.branches,
        transition_graph=tg,
        pruning_log=tuple(pruning_log),
    )
