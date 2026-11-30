"""Transition-preserving Phase 2 chart extraction and replay-gated pruning (plan §4.2).

Records ordered 3D cell transitions (segments are subdivided so no cell is skipped and
out-of-grid gaps break the sequence; includes vertical transitions and turn triples) from
converged Phase 1 trajectories. Trajectories of one entry stream are clustered in 3D
(lateral + altitude profile); outlier clusters beyond ``max_branches_per_stream`` are
reported as unassigned, never merged. Each branch centerline is an observed member chosen by
density (``phase1.rho``), simplified by RDP + optional RF fitting, and the fitted path is
validated against the transition graph and the source centerline. Replay-gated pruning removes
rare branches only when every affected wave replays successfully without them.
"""

from __future__ import annotations

import dataclasses
import math
from collections import Counter, defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

import numpy as np
from numpy.typing import NDArray

from mountaincarve.env import TmaEnvironment, Trajectory4D
from mountaincarve.grid import Grid3D
from mountaincarve.inner.simulator import (StrangetideSimulator, WaypointNode, filleted_approach,
    min_turn_radius_nm, nodes_polyline, tangent_final, leg_length_nm)
from mountaincarve.outer.phase1 import Phase1Result

if TYPE_CHECKING:
    from mountaincarve.chart.sequencer import ChartSequencerConfig

Cell3D = tuple[int, int, int]  # (k, j, i)

# Prototype simulation assumptions (plan §4.2; provisional placeholders)
PROTO_MIN_LEG_NM = 2.5
PROTO_MIN_FINAL_NM = 4.0
PROTO_MAX_INTERCEPT_DEG = 30.0


# ---------------------------------------------------------------------------
# Cell sequences (Codex M08)
# ---------------------------------------------------------------------------


def _subdivide_xyz(
    xyz: NDArray[np.float64], grid: Grid3D, max_step_frac: float = 0.25
) -> NDArray[np.float64]:
    """Densify a 3D polyline so consecutive points differ by <= a fraction of a cell.

    Also bounds the vertical step by half the thinnest altitude band so no band is skipped.
    """
    p = np.asarray(xyz, dtype=float)
    if len(p) < 2:
        return p
    seg = np.diff(p, axis=0)
    hlen = np.hypot(seg[:, 0], seg[:, 1])
    min_band = float(np.min(np.diff(np.asarray(grid.z_edges, dtype=float))))
    need = np.maximum(hlen / (max_step_frac * grid.cell_nm), np.abs(seg[:, 2]) / (0.5 * min_band))
    n_sub = np.maximum(1, np.ceil(need)).astype(int)
    starts = np.repeat(p[:-1], n_sub, axis=0)
    deltas = np.repeat(seg / n_sub[:, None], n_sub, axis=0)
    offsets = np.concatenate([np.arange(n) for n in n_sub])
    pts = starts + deltas * offsets[:, None]
    return np.vstack([pts, p[-1:]])


def _cell_runs(xyz: NDArray[np.float64], grid: Grid3D) -> list[list[Cell3D]]:
    """Ordered unique consecutive cells of a trajectory, split at out-of-grid gaps."""
    pts = _subdivide_xyz(xyz, grid)
    idx = grid.cell_index(pts[:, 0], pts[:, 1], pts[:, 2])
    runs: list[list[Cell3D]] = []
    cur: list[Cell3D] = []
    for row in idx:
        if row[0] < 0:
            if cur:
                runs.append(cur)
                cur = []
            continue
        cell = (int(row[0]), int(row[1]), int(row[2]))
        if not cur or cur[-1] != cell:
            cur.append(cell)
    if cur:
        runs.append(cur)
    return runs


@dataclass
class TransitionGraph:
    """Ordered 3D cell transition counts and turn-triple counts from Phase 1 trajectories."""

    edge_counts: Counter[tuple[Cell3D, Cell3D]] = field(default_factory=Counter)
    turn_counts: Counter[tuple[Cell3D, Cell3D, Cell3D]] = field(default_factory=Counter)
    cell_visits: Counter[Cell3D] = field(default_factory=Counter)

    def add_trajectory(self, xyz: NDArray[np.float64], grid: Grid3D) -> list[Cell3D]:
        """Record ordered cell visits (segments subdivided; out-of-grid gaps break the chain).

        Returns the concatenation of the in-grid runs. Edges and turn triples are only
        recorded inside a run, never across an out-of-grid gap.
        """
        flat: list[Cell3D] = []
        for seq in _cell_runs(xyz, grid):
            for c in seq:
                self.cell_visits[c] += 1
            for a, b in zip(seq, seq[1:], strict=False):
                self.edge_counts[(a, b)] += 1
            for a, b, c in zip(seq, seq[1:], seq[2:], strict=False):
                self.turn_counts[(a, b, c)] += 1
            flat.extend(seq)
        return flat

    def allows_turn(self, prev_cell: Cell3D, curr_cell: Cell3D, next_cell: Cell3D) -> bool:
        """True iff at least one observed trajectory executed the turn ``prev -> curr -> next``."""
        return self.turn_counts.get((prev_cell, curr_cell, next_cell), 0) > 0


# ---------------------------------------------------------------------------
# Chart data model
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ChartBranch:
    """One discrete arrival route branch (IF -> TF/RF legs -> JOIN -> FAF)."""

    branch_id: str
    entry_fix: str
    nodes: tuple[WaypointNode, ...]
    support_count: int = 1
    wave_ids: tuple[str, ...] = ()
    median_delay_s: float = 0.0
    alt_profile_ft: tuple[float, ...] | None = None  # altitude at each node (same length)
    transition_support: float = math.nan  # fraction of fitted-path cell edges seen in tg
    max_dev_nm: float = math.nan  # max lateral deviation of fitted path from source centerline
    turn_support: float = math.nan  # fraction of fitted-path turn triples seen in tg

    @property
    def n_legs(self) -> int:
        return max(0, len(self.nodes) - 1)


@dataclass(frozen=True)
class WaveReplayRecord:
    """Baseline vs reduced-chart replay of one affected wave during pruning."""

    wave_id: str
    baseline_ok: bool
    baseline_cost: float | None = None
    reduced_ok: bool | None = None  # None: reduced replay not attempted
    reduced_cost: float | None = None


@dataclass(frozen=True)
class PruningDecision:
    """Log of one replay-gated pruning evaluation (plan §4.2)."""

    branch_id: str
    entry_fix: str
    support_count: int
    affected_waves: tuple[str, ...]
    pruned: bool
    reason: str
    replays: tuple[WaveReplayRecord, ...] = ()
    worst_degradation_frac: float | None = None


@dataclass(frozen=True)
class UnassignedFlight:
    """A flight whose trajectory cluster did not get a branch (reported, not hidden)."""

    wave_id: str
    flight_id: str
    entry_fix: str


@dataclass(frozen=True)
class ProcedureChart:
    """Extracted (or hand-designed) discrete TMA arrival procedure chart."""

    name: str
    branches: tuple[ChartBranch, ...]
    transition_graph: TransitionGraph | None = None
    pruning_log: tuple[PruningDecision, ...] = ()
    unassigned: tuple[UnassignedFlight, ...] = ()
    validation: tuple[str, ...] = ()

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
            unassigned=self.unassigned,
            validation=self.validation,
        )


# ---------------------------------------------------------------------------
# Polyline helpers
# ---------------------------------------------------------------------------


def _point_segment_dist(
    pts: NDArray[np.float64], a: NDArray[np.float64], b: NDArray[np.float64]
) -> NDArray[np.float64]:
    """Distance from each of ``pts`` to the closed segment ``a-b``."""
    vec = b - a
    seg2 = float(vec @ vec)
    rel = pts - a
    if seg2 < 1e-18:
        return np.hypot(rel[:, 0], rel[:, 1])
    t = np.clip((rel @ vec) / seg2, 0.0, 1.0)
    proj = a + t[:, None] * vec
    d = pts - proj
    return np.hypot(d[:, 0], d[:, 1])


def _rdp_2d(pts: NDArray[np.float64], eps: float) -> NDArray[np.float64]:
    """Ramer-Douglas-Peucker simplification on ``(n, 2)`` points (point-to-segment distance)."""
    if len(pts) <= 2:
        return pts
    start, end = pts[0], pts[-1]
    dists = _point_segment_dist(pts[1:-1], start, end)
    max_i = int(np.argmax(dists))
    if float(dists[max_i]) > eps:
        left = _rdp_2d(pts[: max_i + 2], eps)
        right = _rdp_2d(pts[max_i + 1 :], eps)
        return np.vstack([left[:-1], right])
    return np.vstack([start, end])


def _arc_resample(pts: NDArray[np.float64], n_pts: int) -> NDArray[np.float64]:
    """Resample ``(n, d)`` polyline by normalized horizontal (first two columns) arc length."""
    if len(pts) < 2:
        return np.repeat(pts[:1], n_pts, axis=0)
    seg = np.diff(pts[:, :2], axis=0)
    cum = np.r_[0.0, np.cumsum(np.hypot(seg[:, 0], seg[:, 1]))]
    total = max(cum[-1], 1e-6)
    s_grid = np.linspace(0.0, total, n_pts)
    return np.column_stack([np.interp(s_grid, cum, pts[:, c]) for c in range(pts.shape[1])])


def _resample_polyline(xy: NDArray[np.float64], n_pts: int = 25) -> NDArray[np.float64]:
    return _arc_resample(xy, n_pts)


def _enforce_min_leg_length(pts: NDArray[np.float64], min_leg_nm: float) -> NDArray[np.float64]:
    """Drop vertices so every leg is >= ``min_leg_nm``; the first point is never dropped.

    If everything collapses to a single too-short leg, the last point is pushed outward along
    the leg direction (``+x`` if the points coincide) so the minimum length holds.
    """
    pts = np.asarray(pts, dtype=float)
    if len(pts) < 2:
        return pts

    def dist(p: NDArray[np.float64], q: NDArray[np.float64]) -> float:
        return float(np.hypot(p[0] - q[0], p[1] - q[1]))

    kept = [pts[0]]
    for p in pts[1:-1]:
        if dist(p, kept[-1]) >= min_leg_nm:
            kept.append(p)
    while len(kept) > 1 and dist(pts[-1], kept[-1]) < min_leg_nm:
        kept.pop()
    last = pts[-1].copy()
    if len(kept) == 1 and dist(last, kept[0]) < min_leg_nm:
        v = last - kept[0]
        n = float(np.hypot(v[0], v[1]))
        u = v / n if n > 1e-9 else np.array([1.0, 0.0])
        last = kept[0] + u * min_leg_nm
    kept.append(last)
    return np.asarray(kept, dtype=float)


def _polyline_to_chart_nodes(
    xy: NDArray[np.float64],
    *,
    rdp_eps_nm: float = 1.8,
    min_leg_nm: float = PROTO_MIN_LEG_NM,
    min_final_nm: float = PROTO_MIN_FINAL_NM,
    branch_prefix: str = "B",
    fit_rf: bool = True,
    max_cas_kt: float = 280.0,
    rf_alt_ft: float = 8_000.0,
    observed_join_nm: float | None = None,
) -> tuple[WaypointNode, ...]:
    """Fit an observed prefix and a tangent RF final; score along the entire observed track.

    Prefix truncation is a fit variable. Keeping the last turn's sampled vertices
    as TF corners would turn twice. Compare all RDP prefixes and retain a radius
    and cut with legal leg lengths and the smallest full-track fitting error.
    """
    xy = np.asarray(xy, dtype=float)
    simp = _rdp_2d(xy, rdp_eps_nm)
    s_join = max(min_final_nm, observed_join_nm or min_final_nm)
    if observed_join_nm is None and len(simp) >= 2 and np.linalg.norm(simp[-1]) < 1e-6:
        # An already straight observed leg can establish a longer final.
        for x, y in simp[-2::-1]:
            if abs(y) > 1e-6 or x >= 0:
                break
            s_join = max(s_join, -x)
    radius = 1.25 * min_turn_radius_nm(max_cas_kt, rf_alt_ft)
    source = _arc_resample(xy, 64)
    origin = WaypointNode(*xy[0], "IF", ident=f"{branch_prefix}0")
    best = None
    best_error = math.inf
    fixed = []
    for i in range(max(1, len(simp)-1)):
        if i:
            fixed.append(WaypointNode(*simp[i], ident=f"{branch_prefix}{i}"))
        last = fixed[-1] if fixed else origin
        # Increasing the bank radius can give a small-angle RF the chart's
        # minimum leg length. Very large radii cannot improve a finite-source fit.
        r = radius
        while r <= max(radius*2, 2*float(np.linalg.norm(np.ptp(xy, axis=0)))):
            try:
                if fit_rf:
                    route = filleted_approach(origin, fixed, s_join, r)
                else:
                    route = [origin, *fixed, *tangent_final(last.x_nm, last.y_nm, s_join, r)]
            except ValueError:
                break
            lengths = [leg_length_nm(a,b) for a,b in zip(route,route[1:])]
            if len(route) >= 3 and all(d >= min_leg_nm - 1e-6 for d in lengths[:-1]):
                fitted = _arc_resample(nodes_polyline(route), 64)
                error = float(np.mean(np.linalg.norm(fitted-source,axis=1)**2))
                if error < best_error:
                    best, best_error = tuple(route), error
                break
            r *= 2
    if best is not None:
        return best
    # Keep genuinely close-in, unchartable input diagnosable by validate_chart.
    return tuple([origin, *tangent_final(origin.x_nm, origin.y_nm, s_join, radius)])


# ---------------------------------------------------------------------------
# Fitted-path sampling and validation (Codex H03 / H06)
# ---------------------------------------------------------------------------


def _sample_nodes_xy(
    nodes: tuple[WaypointNode, ...], step_nm: float = 0.5
) -> tuple[NDArray[np.float64], NDArray[np.float64]]:
    """Dense ``(m, 2)`` node route (RF arcs sampled) + cumulative length at each node."""
    pts: list[NDArray[np.float64]] = [np.array([[nodes[0].x_nm, nodes[0].y_nm]])]
    cum_nodes = [0.0]
    total = 0.0
    for prev, nd in zip(nodes, nodes[1:], strict=False):
        p0 = np.array([prev.x_nm, prev.y_nm])
        p1 = np.array([nd.x_nm, nd.y_nm])
        if nd.kind == "RF" and nd.center_x_nm is not None and nd.radius_nm:
            cx, cy = float(nd.center_x_nm), float(nd.center_y_nm or 0.0)
            a0 = math.atan2(p0[1] - cy, p0[0] - cx)
            a1 = math.atan2(p1[1] - cy, p1[0] - cx)
            if nd.turn_left:
                sweep = (a1 - a0) % (2.0 * math.pi)
            else:
                sweep = -((a0 - a1) % (2.0 * math.pi))
            n = max(2, int(math.ceil(abs(sweep) * nd.radius_nm / step_nm)) + 1)
            ang = np.linspace(a0, a0 + sweep, n)
            seg = np.column_stack(
                [cx + nd.radius_nm * np.cos(ang), cy + nd.radius_nm * np.sin(ang)]
            )
        else:
            n = max(2, int(math.ceil(float(np.hypot(*(p1 - p0))) / step_nm)) + 1)
            seg = np.column_stack([np.linspace(p0[0], p1[0], n), np.linspace(p0[1], p1[1], n)])
        d = np.diff(seg, axis=0)
        total += float(np.sum(np.hypot(d[:, 0], d[:, 1])))
        cum_nodes.append(total)
        pts.append(seg[1:])
    return np.vstack(pts), np.asarray(cum_nodes, dtype=float)


def _cum_length(pts: NDArray[np.float64]) -> NDArray[np.float64]:
    d = np.diff(pts[:, :2], axis=0)
    return np.r_[0.0, np.cumsum(np.hypot(d[:, 0], d[:, 1]))]


def _nodes_xyz(
    nodes: tuple[WaypointNode, ...], alts: tuple[float, ...], step_nm: float = 0.5
) -> NDArray[np.float64]:
    """Sample the node route with the per-node altitude profile -> ``(m, 3)``."""
    xy, cum_nodes = _sample_nodes_xy(nodes, step_nm)
    s = _cum_length(xy)
    xp = cum_nodes + np.arange(len(cum_nodes)) * 1e-9  # keep abscissa strictly increasing
    z = np.interp(s, xp, np.asarray(alts, dtype=float))
    return np.column_stack([xy, z])


def _project_onto_polyline(
    q: NDArray[np.float64], poly_xyz: NDArray[np.float64], s_min: float = -1.0
) -> tuple[float, float]:
    """Nearest point of ``q`` (x, y) on the polyline with arc parameter >= ``s_min``.

    Returns ``(arc_param, altitude_ft)``.
    """
    cum = _cum_length(poly_xyz)
    a = poly_xyz[:-1, :2]
    b = poly_xyz[1:, :2]
    vec = b - a
    seg2 = np.maximum(np.einsum("ij,ij->i", vec, vec), 1e-18)
    t = np.clip(np.einsum("ij,ij->i", q - a, vec) / seg2, 0.0, 1.0)
    proj = a + t[:, None] * vec
    d = np.hypot(proj[:, 0] - q[0], proj[:, 1] - q[1])
    s_at = cum[:-1] + t * (cum[1:] - cum[:-1])
    ok = s_at >= s_min - 1e-9
    if not np.any(ok):
        ok = np.ones_like(ok)
    best = int(np.argmin(np.where(ok, d, np.inf)))
    z = poly_xyz[best, 2] + t[best] * (poly_xyz[best + 1, 2] - poly_xyz[best, 2])
    return float(s_at[best]), float(z)


def _node_altitudes(
    nodes: tuple[WaypointNode, ...], center_xyz: NDArray[np.float64]
) -> tuple[float, ...]:
    """Altitude at each node: the source member's altitude at the nearest point of its path.

    The projection parameter is kept monotone along the route so a path that loops past its
    own future (e.g. extended downwind) is not matched to the wrong portion.
    """
    out: list[float] = []
    s_prev = -1.0
    last = len(nodes) - 1
    for k, nd in enumerate(nodes):
        if k == 0:
            out.append(float(center_xyz[0, 2]))
            s_prev = 0.0
        elif k == last:
            out.append(float(center_xyz[-1, 2]))
        else:
            s, z = _project_onto_polyline(np.array([nd.x_nm, nd.y_nm]), center_xyz, s_prev)
            s_prev = max(s_prev, s)
            out.append(z)
    return tuple(out)


def _max_deviation_nm(fitted_xy: NDArray[np.float64], source_xy: NDArray[np.float64]) -> float:
    """Maximum distance from any fitted sample to the source polyline."""
    best = np.full(len(fitted_xy), np.inf)
    for a, b in zip(source_xy[:-1], source_xy[1:], strict=False):
        best = np.minimum(best, _point_segment_dist(fitted_xy, a, b))
    return float(np.max(best)) if len(best) else 0.0


def _transition_support(
    fitted_xyz: NDArray[np.float64], grid: Grid3D, tg: TransitionGraph
) -> tuple[float, float]:
    """``(edge_support, turn_support)`` of the fitted path against the transition graph.

    ``edge_support``: fraction of cell-to-cell transitions seen in ``tg.edge_counts``.
    ``turn_support``: fraction of horizontal turn triples (change of cell step direction)
    accepted by ``tg.allows_turn``. Both are 1.0 when there is nothing to check.
    """
    n_edge = n_edge_ok = n_turn = n_turn_ok = 0
    for seq in _cell_runs(fitted_xyz, grid):
        for a, b in zip(seq, seq[1:], strict=False):
            n_edge += 1
            n_edge_ok += tg.edge_counts.get((a, b), 0) > 0
        for a, b, c in zip(seq, seq[1:], seq[2:], strict=False):
            d1 = (b[1] - a[1], b[2] - a[2])
            d2 = (c[1] - b[1], c[2] - b[2])
            if d1 != (0, 0) and d2 != (0, 0) and d1 != d2:
                n_turn += 1
                n_turn_ok += tg.allows_turn(a, b, c)
    return (n_edge_ok / n_edge if n_edge else 1.0, n_turn_ok / n_turn if n_turn else 1.0)


@dataclass(frozen=True)
class FitResult:
    nodes: tuple[WaypointNode, ...]
    alts: tuple[float, ...]
    transition_support: float
    turn_support: float
    max_dev_nm: float
    passed: bool
    attempt: int


def _fit_centerline(
    center_xyz: NDArray[np.float64],
    grid: Grid3D,
    tg: TransitionGraph,
    *,
    branch_prefix: str,
    rdp_eps_nm: float,
    fit_rf: bool,
    min_final_nm: float,
    observed_join_nm: float | None = None,
    min_leg_nm: float = PROTO_MIN_LEG_NM,
    max_cas_kt: float = 280.0,
    max_dev_nm: float = 4.0,
    min_transition_support: float = 0.6,
    min_turn_support: float = 0.5,
) -> FitResult:
    """Fit nodes to the source centerline; retry tighter/without RF if evidence disagrees."""
    attempts = [(rdp_eps_nm, fit_rf), (rdp_eps_nm * 0.5, False), (rdp_eps_nm * 0.25, False)]
    rf_alt = float(np.clip(np.max(center_xyz[:, 2]), 3_000.0, 11_000.0))
    best: FitResult | None = None
    best_viol = math.inf
    for ai, (eps, rf) in enumerate(attempts):
        nodes = _polyline_to_chart_nodes(
            center_xyz[:, :2],
            rdp_eps_nm=eps,
            min_leg_nm=min_leg_nm,
            min_final_nm=min_final_nm,
            branch_prefix=branch_prefix,
            fit_rf=rf,
            max_cas_kt=max_cas_kt,
            rf_alt_ft=rf_alt,
            observed_join_nm=observed_join_nm,
        )
        alts = _node_altitudes(nodes, center_xyz)
        fitted = _nodes_xyz(nodes, alts)
        dev = _max_deviation_nm(fitted[:, :2], center_xyz[:, :2])
        sup, tsup = _transition_support(fitted, grid, tg)
        passed = dev <= max_dev_nm and sup >= min_transition_support and tsup >= min_turn_support
        res = FitResult(nodes, alts, sup, tsup, dev, passed, ai)
        if passed:
            return res
        viol = (
            max(0.0, dev - max_dev_nm) / max(max_dev_nm, 1e-9)
            + max(0.0, min_transition_support - sup)
            + max(0.0, min_turn_support - tsup)
        )
        if viol < best_viol:
            best, best_viol = res, viol
    assert best is not None
    return best


# ---------------------------------------------------------------------------
# 3D clustering and density-based centerline (Codex H03, Gemini C2)
# ---------------------------------------------------------------------------

StreamItem = tuple[str, Trajectory4D, float]  # (wave_id, trajectory, delay_s)


def _traj_signature(tr: Trajectory4D, n_pts: int = 25) -> NDArray[np.float64]:
    return _arc_resample(np.asarray(tr.xyz, dtype=float), n_pts)


def _signature_distance(
    a: NDArray[np.float64], b: NDArray[np.float64], alt_weight_nm_per_kft: float
) -> float:
    """Mean lateral distance (NM) plus scaled mean altitude difference between signatures."""
    lat = float(np.mean(np.hypot(a[:, 0] - b[:, 0], a[:, 1] - b[:, 1])))
    vert = float(np.mean(np.abs(a[:, 2] - b[:, 2]))) / 1000.0 * alt_weight_nm_per_kft
    return lat + vert


def _cluster_stream_with_overflow(
    items: list[StreamItem],
    cluster_tol_nm: float = 4.5,
    max_branches_per_stream: int = 4,
    alt_weight_nm_per_kft: float | None = None,
) -> tuple[list[list[StreamItem]], list[list[StreamItem]]]:
    """Greedy 3D clustering; returns ``(kept_clusters, overflow_clusters)``.

    Distance = mean lateral distance + ``alt_weight_nm_per_kft`` * mean altitude difference
    (kft). The default weight (1.5 x tolerance per 1,000 ft) never fuses flows >= 1,000 ft
    apart. Clusters are never force-merged: beyond ``max_branches_per_stream`` the
    best-supported clusters are kept and the rest are returned as overflow.
    """
    if not items:
        return [], []
    w = 1.5 * cluster_tol_nm if alt_weight_nm_per_kft is None else alt_weight_nm_per_kft
    sigs = [_traj_signature(tr) for _, tr, _ in items]
    distances = np.array([[_signature_distance(a, b, w) for b in sigs] for a in sigs])
    remaining = list(range(len(items)))
    ranked = []
    while remaining:
        def support(i):
            members = [j for j in remaining if distances[i,j] <= cluster_tol_nm]
            return (-len(members), sum(distances[i,j] for j in members), items[i][0], items[i][1].flight_id)
        medoid = min(remaining, key=support)
        members = [j for j in remaining if distances[medoid,j] <= cluster_tol_nm]
        ranked.append([items[j] for j in members])
        remaining = [j for j in remaining if j not in members]
    return ranked[:max_branches_per_stream], ranked[max_branches_per_stream:]


def _cluster_stream_trajectories(
    items: list[StreamItem],
    cluster_tol_nm: float = 4.5,
    max_branches_per_stream: int = 4,
    alt_weight_nm_per_kft: float | None = None,
) -> list[list[StreamItem]]:
    """Kept clusters of :func:`_cluster_stream_with_overflow` (largest support first)."""
    kept, _ = _cluster_stream_with_overflow(
        items, cluster_tol_nm, max_branches_per_stream, alt_weight_nm_per_kft
    )
    return kept


def _mean_rho_along(xyz: NDArray[np.float64], grid: Grid3D, rho: Any) -> float:
    """Mean ``rho`` over the in-grid subdivided points of a path (0 if none / shape mismatch)."""
    if rho is None or tuple(np.shape(rho)) != grid.shape:
        return 0.0
    pts = _subdivide_xyz(xyz, grid)
    idx = grid.cell_index(pts[:, 0], pts[:, 1], pts[:, 2])
    ok = idx[:, 0] >= 0
    if not np.any(ok):
        return 0.0
    return float(np.mean(np.asarray(rho)[idx[ok, 0], idx[ok, 1], idx[ok, 2]]))


def _select_centerline(
    cluster: list[StreamItem], grid: Grid3D, rho: Any, alt_weight_nm_per_kft: float
) -> int:
    """Index of the observed member with the highest mean ``rho``; ties -> cluster medoid."""
    if len(cluster) == 1:
        return 0
    sigs = [_traj_signature(tr) for _, tr, _ in cluster]
    dist_sum = np.array(
        [sum(_signature_distance(s, o, alt_weight_nm_per_kft) for o in sigs) for s in sigs]
    )
    scores = np.array(
        [_mean_rho_along(np.asarray(tr.xyz, dtype=float), grid, rho) for _, tr, _ in cluster]
    )
    top = np.flatnonzero(scores >= scores.max() - 1e-12)
    return int(top[np.argmin(dist_sum[top])])


def _dedup_xyz(xyz: NDArray[np.float64]) -> NDArray[np.float64]:
    p = np.asarray(xyz, dtype=float)
    if len(p) < 2:
        return p
    d = np.diff(p[:, :2], axis=0)
    keep = np.r_[True, np.hypot(d[:, 0], d[:, 1]) > 1e-6]
    q = p[keep]
    return q if len(q) >= 2 else p[[0, -1]]


def _fit_cluster_branch(
    entry_fix: str,
    bid: str,
    cl: list[StreamItem],
    ci: int,
    env: TmaEnvironment,
    tg: TransitionGraph,
    *,
    join_stations: dict[tuple[str, str], float] | None,
    rdp_eps_nm: float,
    fit_rf: bool,
    min_final_nm: float,
    max_cas_kt: float,
    max_dev_nm: float,
    min_transition_support: float,
    min_turn_support: float,
) -> tuple[ChartBranch, str | None]:
    """Fit one cluster's selected observed centerline into a ``ChartBranch`` and optional note."""
    center_xyz = _dedup_xyz(np.asarray(cl[ci][1].xyz, dtype=float))
    fit = _fit_centerline(
        center_xyz,
        env.grid,
        tg,
        branch_prefix=bid,
        observed_join_nm=(join_stations or {}).get((cl[ci][0], cl[ci][1].flight_id)),
        rdp_eps_nm=rdp_eps_nm,
        fit_rf=fit_rf,
        min_final_nm=min_final_nm,
        max_cas_kt=max_cas_kt,
        max_dev_nm=max_dev_nm,
        min_transition_support=min_transition_support,
        min_turn_support=min_turn_support,
    )
    note: str | None = None
    if not fit.passed:
        note = (
            f"{bid}: fit below thresholds after retries (max_dev={fit.max_dev_nm:.2f} NM, "
            f"edge_support={fit.transition_support:.2f}, "
            f"turn_support={fit.turn_support:.2f})"
        )
    branch = ChartBranch(
        branch_id=bid,
        entry_fix=entry_fix,
        nodes=fit.nodes,
        support_count=len(cl),
        wave_ids=tuple(sorted({wid for wid, _, _ in cl})),
        median_delay_s=float(np.median([d for _, _, d in cl])),
        alt_profile_ft=fit.alts,
        transition_support=fit.transition_support,
        max_dev_nm=fit.max_dev_nm,
        turn_support=fit.turn_support,
    )
    return branch, note


def _select_cluster_representatives(
    clusters: list[list[StreamItem]],
    all_items: list[StreamItem],
    grid: Grid3D,
    rho: Any,
    alt_weight_nm_per_kft: float,
    entry_capture_nm: float | None,
) -> list[int]:
    """Choose one observed representative per cluster by rho, then maximize entry coverage."""
    selected = [_select_centerline(cl, grid, rho, alt_weight_nm_per_kft) for cl in clusters]
    if entry_capture_nm is not None and clusters:
        # Prefer an observed representative that covers previously stranded
        # entries. Keep the density-selected route on ties. Every replacement
        # strictly increases the union of entries captured by the fixed IFs.
        entries = np.array([tr.xyz[0, :2] for _, tr, _ in all_items])
        cover = [
            np.linalg.norm(
                entries[None, :, :] - np.array([tr.xyz[0, :2] for _, tr, _ in cl])[:, None, :],
                axis=2,
            )
            <= entry_capture_nm
            for cl in clusters
        ]
        changed = True
        while changed:
            changed = False
            for i, members in enumerate(cover):
                other = np.zeros(len(entries), dtype=bool)
                for j, k in enumerate(selected):
                    if j != i:
                        other |= cover[j][k]
                scores = (members | other).sum(axis=1)
                k = int(scores.argmax())
                if scores[k] > scores[selected[i]]:
                    selected[i] = k
                    changed = True
    return selected


def _build_branches(
    by_stream: dict[str, list[StreamItem]],
    env: TmaEnvironment,
    tg: TransitionGraph,
    rho: Any,
    *,
    entry_capture_nm: float | None = None,
    join_stations: dict[tuple[str, str], float] | None = None,
    cluster_tol_nm: float = 4.5,
    rdp_eps_nm: float = 1.8,
    fit_rf: bool = True,
    max_branches_per_stream: int = 4,
    alt_weight_nm_per_kft: float | None = None,
    max_cas_kt: float = 280.0,
    max_dev_nm: float = 4.0,
    min_transition_support: float = 0.6,
    min_turn_support: float = 0.5,
) -> tuple[list[ChartBranch], list[UnassignedFlight], list[str]]:
    """Cluster each stream, pick observed centerlines by rho, fit + validate nodes."""
    w = 1.5 * cluster_tol_nm if alt_weight_nm_per_kft is None else alt_weight_nm_per_kft
    min_final = max(PROTO_MIN_FINAL_NM, env.faf_gate.min_stabilized_nm)
    branches: list[ChartBranch] = []
    unassigned: list[UnassignedFlight] = []
    notes: list[str] = []
    for entry_fix in sorted(by_stream):
        kept, overflow = _cluster_stream_with_overflow(
            by_stream[entry_fix], cluster_tol_nm, max_branches_per_stream, w
        )
        for cl in overflow:
            unassigned.extend(UnassignedFlight(wid, tr.flight_id, entry_fix) for wid, tr, _ in cl)
        if overflow:
            n_fl = sum(len(c) for c in overflow)
            notes.append(
                f"{entry_fix}: {len(overflow)} cluster(s) / {n_fl} flight(s) unassigned "
                f"(more than {max_branches_per_stream} clusters)"
            )
        selected = _select_cluster_representatives(
            kept, by_stream[entry_fix], env.grid, rho, w, entry_capture_nm
        )
        for bi, cl in enumerate(kept):
            bid = f"{entry_fix}_B{bi}"
            br, note = _fit_cluster_branch(
                entry_fix,
                bid,
                cl,
                selected[bi],
                env,
                tg,
                join_stations=join_stations,
                rdp_eps_nm=rdp_eps_nm,
                fit_rf=fit_rf,
                min_final_nm=min_final,
                max_cas_kt=max_cas_kt,
                max_dev_nm=max_dev_nm,
                min_transition_support=min_transition_support,
                min_turn_support=min_turn_support,
            )
            if note is not None:
                notes.append(note)
            branches.append(br)
    return branches, unassigned, notes


# ---------------------------------------------------------------------------
# Replay-gated pruning (Codex H05, Gemini H8)
# ---------------------------------------------------------------------------


def _prune_rare_branches(
    chart: ProcedureChart,
    *,
    waves_by_id: dict[str, Any],
    universe_wave_ids: list[str],
    stream_totals: dict[str, int],
    env: TmaEnvironment,
    sim: StrangetideSimulator,
    config: ChartSequencerConfig,
    solve: Callable[..., Any],
    rare_frac: float,
    max_degradation_frac: float,
) -> tuple[ProcedureChart, list[PruningDecision]]:
    """Prune rare branches only on complete, successful baseline + reduced replays."""
    log: list[PruningDecision] = []
    baseline: dict[str, Any] = {}

    def base_of(wid: str) -> Any:
        if wid not in baseline:
            baseline[wid] = solve(waves_by_id[wid], chart, env, sim, config=config)
        return baseline[wid]

    for br in sorted(chart.branches, key=lambda b: b.support_count):
        if len(chart.branches_for(br.entry_fix)) <= 1:
            continue
        frac = br.support_count / max(1, stream_totals.get(br.entry_fix, 1))
        if frac >= rare_frac:
            continue

        affected = {wid for wid in br.wave_ids if wid in waves_by_id}
        for wid in universe_wave_ids:
            sol = base_of(wid)
            if sol.chart_only_feasible and br.branch_id in set(sol.assigned_branches.values()):
                affected.add(wid)
        affected_ids = tuple(sorted(affected))

        def keep(
            reason: str,
            replays: tuple[WaveReplayRecord, ...] = (),
            worst: float | None = None,
            _br: ChartBranch = br,
            _aff: tuple[str, ...] = affected_ids,
        ) -> None:
            log.append(
                PruningDecision(
                    _br.branch_id, _br.entry_fix, _br.support_count, _aff, False, reason,
                    replays, worst,
                )
            )

        if not affected_ids:
            keep("kept: no affected waves to evidence removal")
            continue
        base_recs = {wid: base_of(wid) for wid in affected_ids}
        ok_ids = [wid for wid, s in base_recs.items() if s.chart_only_feasible]
        if not ok_ids:
            keep(
                "kept: baseline replay inconclusive",
                tuple(WaveReplayRecord(w_, False) for w_ in affected_ids),
            )
            continue
        if len(ok_ids) < len(affected_ids):
            bad = ",".join(w_ for w_ in affected_ids if w_ not in ok_ids)
            keep(
                f"kept: baseline replay inconclusive for waves {bad}",
                tuple(
                    WaveReplayRecord(
                        w_, w_ in ok_ids, float(base_recs[w_].j_ops) if w_ in ok_ids else None
                    )
                    for w_ in affected_ids
                ),
            )
            continue

        reduced = chart.without_branch(br.branch_id)
        records: list[WaveReplayRecord] = []
        degs: list[float] = []
        all_ok = True
        for wid in affected_ids:
            b_cost = float(base_recs[wid].j_ops)
            s_red = solve(waves_by_id[wid], reduced, env, sim, config=config)
            r_ok = bool(s_red.chart_only_feasible)
            r_cost = float(s_red.j_ops) if r_ok else None
            records.append(WaveReplayRecord(wid, True, b_cost, r_ok, r_cost))
            if r_cost is not None:
                degs.append((r_cost - b_cost) / max(1.0, b_cost))
            else:
                all_ok = False
        if not all_ok:
            keep("kept: removing branch causes chart-only wave infeasibility", tuple(records))
            continue
        worst = max(degs)
        worst_wid = affected_ids[int(np.argmax(degs))]
        if worst <= max_degradation_frac:
            log.append(
                PruningDecision(
                    br.branch_id,
                    br.entry_fix,
                    br.support_count,
                    affected_ids,
                    True,
                    f"pruned: all {len(affected_ids)} affected wave(s) replay feasibly; worst "
                    f"per-wave ops cost change {worst * 100:+.1f}%",
                    tuple(records),
                    worst,
                )
            )
            chart = reduced
            baseline.clear()
        else:
            keep(
                f"kept: replay degraded ops cost by {worst * 100:+.1f}% (wave {worst_wid})",
                tuple(records),
                worst,
            )
    return chart, log


def _enforce_branch_budget(
    chart: ProcedureChart,
    *,
    max_branches_per_stream: int,
    waves_by_id: dict[str, Any],
    universe_wave_ids: list[str],
    env: TmaEnvironment,
    sim: StrangetideSimulator,
    config: ChartSequencerConfig,
    solve: Callable[..., Any],
) -> tuple[ProcedureChart, list[PruningDecision], set[str]]:
    """Trim streams exceeding ``max_branches_per_stream`` using replay completion, support, and cost.

    Returns ``(trimmed_chart, budget_decisions, broken_branch_ids)`` where ``broken_branch_ids``
    are branches whose removal reduced the count of chart-only feasible waves.
    """
    log: list[PruningDecision] = []
    broken: set[str] = set()
    baseline: dict[str, Any] = {
        wid: solve(waves_by_id[wid], chart, env, sim, config=config) for wid in universe_wave_ids
    }
    for entry_fix in sorted({b.entry_fix for b in chart.branches}):
        while len(chart.branches_for(entry_fix)) > max_branches_per_stream:
            stream_branches = chart.branches_for(entry_fix)
            base_ok = sum(1 for s in baseline.values() if s.chart_only_feasible)
            best_key: tuple[int, int, float, str] | None = None
            best_choice: tuple[
                ChartBranch,
                ProcedureChart,
                dict[str, Any],
                list[WaveReplayRecord],
                float | None,
                int,
            ] | None = None
            for br in stream_branches:
                reduced = chart.without_branch(br.branch_id)
                affected_ids = tuple(
                    wid
                    for wid in universe_wave_ids
                    if baseline[wid].chart_only_feasible
                    and br.branch_id in set(baseline[wid].assigned_branches.values())
                )
                cand_base = dict(baseline)
                records: list[WaveReplayRecord] = []
                cost_delta = 0.0
                degs: list[float] = []
                for wid in affected_ids:
                    b_cost = float(baseline[wid].j_ops)
                    s_red = solve(waves_by_id[wid], reduced, env, sim, config=config)
                    cand_base[wid] = s_red
                    r_ok = bool(s_red.chart_only_feasible)
                    r_cost = float(s_red.j_ops) if r_ok else None
                    records.append(WaveReplayRecord(wid, True, b_cost, r_ok, r_cost))
                    if r_cost is not None:
                        cost_delta += r_cost - b_cost
                        degs.append((r_cost - b_cost) / max(1.0, b_cost))
                n_ok = sum(1 for s in cand_base.values() if s.chart_only_feasible)
                worst = max(degs) if degs else None
                key = (-n_ok, br.support_count, cost_delta, br.branch_id)
                if best_key is None or key < best_key:
                    best_key = key
                    best_choice = (br, reduced, cand_base, records, worst, n_ok)
            assert best_choice is not None
            br, reduced, cand_base, records, worst, n_ok = best_choice
            if n_ok < base_ok:
                broken.add(br.branch_id)
            aff = tuple(r.wave_id for r in records)
            reason = (
                f"pruned (budget <= {max_branches_per_stream}): "
                f"{n_ok}/{len(universe_wave_ids)} waves complete"
                + (f"; worst ops cost change {worst * 100:+.1f}%" if worst is not None else "")
            )
            log.append(
                PruningDecision(
                    br.branch_id,
                    br.entry_fix,
                    br.support_count,
                    aff,
                    True,
                    reason,
                    tuple(records),
                    worst,
                )
            )
            chart = reduced
            baseline = cand_base
    return chart, log, broken


def _with_geometry_violations(
    chart: ProcedureChart, env: TmaEnvironment, max_cas_kt: float
) -> ProcedureChart:
    """Append geometry-validator violations to ``chart.validation`` (reported, never fatal)."""
    from mountaincarve.chart.validate import validate_chart

    found = validate_chart(chart, env, max_cas_kt=max_cas_kt)
    if not found:
        return chart
    msgs = tuple(f"{v.kind}: {v.branch_id}: {v.detail}" for v in found)
    return dataclasses.replace(chart, validation=chart.validation + msgs)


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
    max_branches_per_stream: int = 4,
    alt_weight_nm_per_kft: float | None = None,
    max_cas_kt: float = 280.0,
    max_dev_nm: float = 4.0,
    min_transition_support: float = 0.6,
    min_turn_support: float = 0.5,
    prune_config: ChartSequencerConfig | None = None,
) -> ProcedureChart:
    """Extract a transition-preserving discrete chart from converged Phase 1 solutions."""
    tg = TransitionGraph()
    by_stream: dict[str, list[StreamItem]] = defaultdict(list)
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

    from mountaincarve.chart.sequencer import ChartSequencerConfig, solve_wave_on_chart

    cfg = prune_config or ChartSequencerConfig(turn_in_mode=turn_in_mode, beam_width=2, cps=2)
    join_stations = {
        (wid, fid): ch.join.s_join_nm
        for wid in phase1.feasible_wave_ids
        for fid, ch in getattr(phase1.solutions[wid], "chains", {}).items()
    }
    w = 1.5 * cluster_tol_nm if alt_weight_nm_per_kft is None else alt_weight_nm_per_kft
    min_final = max(PROTO_MIN_FINAL_NM, env.faf_gate.min_stabilized_nm)
    capture_nm = getattr(cfg, "entry_capture_nm", None)

    kept_by_stream: dict[str, list[list[StreamItem]]] = {}
    overflow_by_stream: dict[str, list[list[StreamItem]]] = {}
    branches: list[ChartBranch] = []
    fit_notes: dict[str, str] = {}
    branch_clusters: dict[str, list[StreamItem]] = {}
    unassigned: list[UnassignedFlight] = []
    unassigned_notes: list[str] = []

    for entry_fix in sorted(by_stream):
        kept, overflow = _cluster_stream_with_overflow(
            by_stream[entry_fix], cluster_tol_nm, max_branches_per_stream, w
        )
        kept_by_stream[entry_fix] = kept
        overflow_by_stream[entry_fix] = overflow
        for cl in overflow:
            unassigned.extend(UnassignedFlight(wid, tr.flight_id, entry_fix) for wid, tr, _ in cl)
        if overflow:
            n_fl = sum(len(c) for c in overflow)
            unassigned_notes.append(
                f"{entry_fix}: {len(overflow)} cluster(s) / {n_fl} flight(s) unassigned "
                f"(more than {max_branches_per_stream} clusters)"
            )
        selected = _select_cluster_representatives(
            kept, by_stream[entry_fix], env.grid, phase1.rho, w, capture_nm
        )
        for bi, cl in enumerate(kept):
            bid = f"{entry_fix}_B{bi}"
            br, note = _fit_cluster_branch(
                entry_fix,
                bid,
                cl,
                selected[bi],
                env,
                tg,
                join_stations=join_stations,
                rdp_eps_nm=rdp_eps_nm,
                fit_rf=fit_rf,
                min_final_nm=min_final,
                max_cas_kt=max_cas_kt,
                max_dev_nm=max_dev_nm,
                min_transition_support=min_transition_support,
                min_turn_support=min_turn_support,
            )
            if note is not None:
                fit_notes[bid] = note
            branch_clusters[bid] = cl
            branches.append(br)

    chart = ProcedureChart(
        name=name,
        branches=tuple(branches),
        transition_graph=tg,
        unassigned=tuple(unassigned),
        validation=tuple(unassigned_notes + [fit_notes[b.branch_id] for b in branches if b.branch_id in fit_notes]),
    )

    if not replay_prune or not branches:
        return _with_geometry_violations(chart, env, max_cas_kt)

    universe_wave_ids = [wid for wid in phase1.feasible_wave_ids if wid in waves_by_id]
    promoted_overflow = False
    if any(overflow_by_stream.values()) and universe_wave_ids:
        base_sols = {
            wid: solve_wave_on_chart(waves_by_id[wid], chart, env, sim, config=cfg)
            for wid in universe_wave_ids
        }
        failed_wids = [wid for wid, s in base_sols.items() if not s.chart_only_feasible]
        if failed_wids:
            extra_branches: list[ChartBranch] = []
            extra_notes: dict[str, str] = {}
            extra_clusters: dict[str, list[StreamItem]] = {}
            for entry_fix in sorted(overflow_by_stream):
                overflow = overflow_by_stream[entry_fix]
                if not overflow:
                    continue
                offset = len(kept_by_stream[entry_fix])
                selected = _select_cluster_representatives(
                    overflow, by_stream[entry_fix], env.grid, phase1.rho, w, capture_nm
                )
                for oi, cl in enumerate(overflow):
                    bid = f"{entry_fix}_B{offset + oi}"
                    br, note = _fit_cluster_branch(
                        entry_fix,
                        bid,
                        cl,
                        selected[oi],
                        env,
                        tg,
                        join_stations=join_stations,
                        rdp_eps_nm=rdp_eps_nm,
                        fit_rf=fit_rf,
                        min_final_nm=min_final,
                        max_cas_kt=max_cas_kt,
                        max_dev_nm=max_dev_nm,
                        min_transition_support=min_transition_support,
                        min_turn_support=min_turn_support,
                    )
                    if note is not None:
                        extra_notes[bid] = note
                    extra_clusters[bid] = cl
                    extra_branches.append(br)
            expanded = ProcedureChart(
                name=name,
                branches=chart.branches + tuple(extra_branches),
                transition_graph=tg,
            )
            recovered = sum(
                1
                for wid in failed_wids
                if solve_wave_on_chart(waves_by_id[wid], expanded, env, sim, config=cfg).chart_only_feasible
            )
            if recovered > 0:
                chart = expanded
                fit_notes.update(extra_notes)
                branch_clusters.update(extra_clusters)
                promoted_overflow = True

    chart, log = _prune_rare_branches(
        chart,
        waves_by_id=waves_by_id,
        universe_wave_ids=universe_wave_ids,
        stream_totals={fix: len(items) for fix, items in by_stream.items()},
        env=env,
        sim=sim,
        config=cfg,
        solve=solve_wave_on_chart,
        rare_frac=rare_frac,
        max_degradation_frac=max_degradation_frac,
    )

    broken_ids: set[str] = set()
    if any(len(chart.branches_for(fix)) > max_branches_per_stream for fix in by_stream):
        chart, budget_log, broken_ids = _enforce_branch_budget(
            chart,
            max_branches_per_stream=max_branches_per_stream,
            waves_by_id=waves_by_id,
            universe_wave_ids=universe_wave_ids,
            env=env,
            sim=sim,
            config=cfg,
            solve=solve_wave_on_chart,
        )
        log.extend(budget_log)

    final_unassigned: list[UnassignedFlight] = []
    if not promoted_overflow:
        final_unassigned.extend(unassigned)
    for bid in sorted(broken_ids):
        for wid, tr, _ in branch_clusters.get(bid, ()):
            fix = bid.rsplit("_B", 1)[0]
            final_unassigned.append(UnassignedFlight(wid, tr.flight_id, fix))

    final_notes: list[str] = []
    if final_unassigned:
        by_fix_un: dict[str, list[UnassignedFlight]] = defaultdict(list)
        for u in final_unassigned:
            by_fix_un[u.entry_fix].append(u)
        for fix in sorted(by_fix_un):
            final_notes.append(
                f"{fix}: {len(by_fix_un[fix])} flight(s) unassigned "
                f"(exceeded {max_branches_per_stream} branches/stream)"
            )
    for b in chart.branches:
        if b.branch_id in fit_notes:
            final_notes.append(fit_notes[b.branch_id])

    pruned = ProcedureChart(
        name=chart.name,
        branches=chart.branches,
        transition_graph=tg,
        pruning_log=tuple(log),
        unassigned=tuple(final_unassigned),
        validation=tuple(final_notes),
    )
    return _with_geometry_violations(pruned, env, max_cas_kt)
