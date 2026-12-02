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
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

import numpy as np
from numpy.typing import NDArray

from mountaincarve.env import (
    ArrivalWave,
    RunwaySpec,
    TmaEnvironment,
    Trajectory4D,
    WindSpec,
    env_is_multi_runway,
    env_runway_spec,
    env_same_runway,
    env_stream_key,
)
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
class StretchVariant:
    """One charted delay-absorbing alternative of a branch (plan §4.2, route graph).

    ``nodes`` is a complete IF -> FAF route that shares the branch's IF and upstream fixes and
    differs only by the delay element: ``leg`` (fly a charted leg from the entry and turn in
    at ``fraction`` of its length; a second leg of the same entry is ``leg2``), ``trombone``
    (join the final ``fraction`` of the way out along the extended centerline), ``dogleg``
    (one offset fix at ``fraction`` of its maximum offset) or ``hold`` (``fraction`` = number
    of racetrack circuits).
    """

    ident: str
    kind: str  # "leg" | "trombone" | "dogleg" | "hold"
    fraction: float
    nodes: tuple[WaypointNode, ...]
    extra_nm: float = 0.0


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
    runway: str = ""  # target runway ident (empty = env's default/single runway)
    # Charted delay elements of this branch (route-graph extraction only; empty otherwise).
    stretch: tuple[StretchVariant, ...] = ()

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
    runway: str = ""


@dataclass(frozen=True)
class UnassignedFlight:
    """A flight whose trajectory cluster did not get a branch (reported, not hidden)."""

    wave_id: str
    flight_id: str
    entry_fix: str
    runway: str = ""


@dataclass(frozen=True)
class ProcedureChart:
    """Extracted (or hand-designed) discrete TMA arrival procedure chart."""

    name: str
    branches: tuple[ChartBranch, ...]
    transition_graph: TransitionGraph | None = None
    pruning_log: tuple[PruningDecision, ...] = ()
    unassigned: tuple[UnassignedFlight, ...] = ()
    validation: tuple[str, ...] = ()
    # ``chart.graph.RouteGraph`` when the chart was compiled from a route graph (each branch is
    # then a view of one itinerary); ``None`` for branch-list and hand-designed charts.
    graph: Any = None

    def branches_for(self, entry_fix: str, runway: str | None = None) -> list[ChartBranch]:
        if not runway:
            return [b for b in self.branches if b.entry_fix == entry_fix]
        return [
            b
            for b in self.branches
            if b.entry_fix == entry_fix and (b.runway == runway or b.runway == "")
        ]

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
            graph=self.graph,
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
    runway: RunwaySpec | None = None,
) -> tuple[WaypointNode, ...]:
    """Fit an observed prefix and a tangent RF final; score along the entire observed track.

    Prefix truncation is a fit variable. Keeping the last turn's sampled vertices
    as TF corners would turn twice. Compare all RDP prefixes and retain a radius
    and cut with legal leg lengths and the smallest full-track fitting error.
    """
    xy = np.asarray(xy, dtype=float)
    simp = _rdp_2d(xy, rdp_eps_nm)
    s_join = max(min_final_nm, observed_join_nm or min_final_nm)
    lsimp = runway.to_local_xy(simp) if runway is not None else simp
    if observed_join_nm is None and len(lsimp) >= 2 and np.linalg.norm(lsimp[-1]) < 1e-6:
        # An already straight observed leg can establish a longer final.
        for x, y in lsimp[-2::-1]:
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
                    route = filleted_approach(origin, fixed, s_join, r, runway=runway)
                else:
                    route = [origin, *fixed, *tangent_final(last.x_nm, last.y_nm, s_join, r, runway=runway)]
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
    return tuple([origin, *tangent_final(origin.x_nm, origin.y_nm, s_join, radius, runway=runway)])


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
    runway: RunwaySpec | None = None,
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
            runway=runway,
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


def _mean_rho_along(
    xyz: NDArray[np.float64],
    grid: Grid3D,
    rho: Any,
    *,
    exclude_final_nm: float = 4.5,
    runway: RunwaySpec | None = None,
) -> float:
    """Mean upstream ``rho`` over in-grid subdivided points (0 if none / shape mismatch)."""
    if rho is None or tuple(np.shape(rho)) != grid.shape:
        return 0.0
    pts = _subdivide_xyz(xyz, grid)
    if exclude_final_nm > 0.0:
        lxy = runway.to_local_xy(pts[:, :2]) if runway is not None else pts[:, :2]
        up = ~((lxy[:, 0] >= -exclude_final_nm) & (np.abs(lxy[:, 1]) <= 1.0))
        if np.any(up):
            pts = pts[up]
    idx = grid.cell_index(pts[:, 0], pts[:, 1], pts[:, 2])
    ok = idx[:, 0] >= 0
    if not np.any(ok):
        return 0.0
    return float(np.mean(np.asarray(rho)[idx[ok, 0], idx[ok, 1], idx[ok, 2]]))


def _member_rank_scores(
    cluster: list[StreamItem],
    grid: Grid3D,
    rho: Any,
    alt_weight_nm_per_kft: float,
    runway: RunwaySpec | None = None,
) -> tuple[NDArray[np.float64], NDArray[np.float64]]:
    """Return ``(mean_dist_to_cluster, upstream_mean_rho)`` for each member of ``cluster``."""
    n = len(cluster)
    if n == 1:
        return np.zeros(1, dtype=float), np.array(
            [_mean_rho_along(np.asarray(cluster[0][1].xyz, dtype=float), grid, rho, runway=runway)],
            dtype=float,
        )
    sigs = [_traj_signature(tr) for _, tr, _ in cluster]
    dist_sum = np.array(
        [sum(_signature_distance(s, o, alt_weight_nm_per_kft) for o in sigs) for s in sigs],
        dtype=float,
    )
    mean_dist = dist_sum / (n - 1)
    scores = np.array(
        [_mean_rho_along(np.asarray(tr.xyz, dtype=float), grid, rho, runway=runway) for _, tr, _ in cluster],
        dtype=float,
    )
    return mean_dist, scores


def _select_centerline(
    cluster: list[StreamItem],
    grid: Grid3D,
    rho: Any,
    alt_weight_nm_per_kft: float,
    *,
    medoid_band_nm: float = 0.75,
    runway: RunwaySpec | None = None,
) -> int:
    """Index of the highest-upstream-``rho`` member within ``medoid_band_nm`` of the medoid."""
    if len(cluster) == 1:
        return 0
    mean_dist, scores = _member_rank_scores(cluster, grid, rho, alt_weight_nm_per_kft, runway=runway)
    core = np.flatnonzero(mean_dist <= mean_dist.min() + medoid_band_nm + 1e-12)
    core_scores = scores[core]
    top = core[core_scores >= core_scores.max() - 1e-12]
    return int(top[np.argmin(mean_dist[top])])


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
    runway: str = "",
) -> tuple[ChartBranch, str | None]:
    """Fit one cluster's selected observed centerline into a ``ChartBranch`` and optional note."""
    rwy = env_runway_spec(env, runway)
    center_xyz = _dedup_xyz(np.asarray(cl[ci][1].xyz, dtype=float))
    fit = _fit_centerline(
        center_xyz,
        env.grid,
        tg,
        branch_prefix=bid,
        observed_join_nm=(join_stations or {}).get((cl[ci][0], cl[ci][1].flight_id)),
        rdp_eps_nm=rdp_eps_nm,
        fit_rf=fit_rf,
        min_final_nm=max(min_final_nm, float(rwy.faf_gate.min_stabilized_nm)),
        max_cas_kt=max_cas_kt,
        max_dev_nm=max_dev_nm,
        min_transition_support=min_transition_support,
        min_turn_support=min_turn_support,
        runway=rwy,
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
        runway=runway,
    )
    return branch, note


def _select_cluster_representatives(
    clusters: list[list[StreamItem]],
    all_items: list[StreamItem],
    grid: Grid3D,
    rho: Any,
    alt_weight_nm_per_kft: float,
    entry_capture_nm: float | None,
    runway: RunwaySpec | None = None,
) -> list[int]:
    """Choose one observed representative per cluster by rho, then maximize entry coverage."""
    selected = [
        _select_centerline(cl, grid, rho, alt_weight_nm_per_kft, runway=runway) for cl in clusters
    ]
    if entry_capture_nm is not None and clusters:
        # Prefer an observed representative that covers previously stranded
        # entries. Among members achieving the best coverage, prefer the medoid
        # core / highest upstream density rather than an edge outlier.
        entries = np.array([tr.xyz[0, :2] for _, tr, _ in all_items])
        ranks = [
            _member_rank_scores(cl, grid, rho, alt_weight_nm_per_kft, runway=runway) for cl in clusters
        ]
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
                best_cov = int(scores.max())
                if best_cov > int(scores[selected[i]]):
                    tied = np.flatnonzero(scores == best_cov)
                    md, rh = ranks[i]
                    k = int(min(tied, key=lambda idx: (round(float(md[idx]), 1), -float(rh[idx]), int(idx))))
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
    stream_totals: dict[tuple[str, str], int] | dict[str, int],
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
        if len(chart.branches_for(br.entry_fix, br.runway or None)) <= 1:
            continue
        tot = stream_totals.get((br.entry_fix, br.runway), stream_totals.get(br.entry_fix, 1))
        frac = br.support_count / max(1, tot)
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
    for entry_fix, rwy_id in sorted({(b.entry_fix, b.runway) for b in chart.branches}):
        while len(chart.branches_for(entry_fix, rwy_id or None)) > max_branches_per_stream:
            stream_branches = chart.branches_for(entry_fix, rwy_id or None)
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


def _insert_merge_fix_on_trunk(
    trunk: ChartBranch,
    leg_idx: int,
    px: float,
    py: float,
    merge_ident: str,
    *,
    min_leg_nm: float = PROTO_MIN_LEG_NM,
) -> tuple[ChartBranch, int] | None:
    """Insert (or reuse) a shared TF merge fix ``(px, py)`` on straight leg ``leg_idx-1 -> leg_idx``.

    Returns ``(updated_trunk, merge_node_index)`` or ``None`` if splitting violates ``min_leg_nm``
    or targets an RF/final leg.
    """
    nodes = list(trunk.nodes)
    if leg_idx < 1 or leg_idx >= len(nodes) - 1:
        return None
    p0, p1 = nodes[leg_idx - 1], nodes[leg_idx]
    if p1.kind != "TF":
        return None
    d0 = math.hypot(px - p0.x_nm, py - p0.y_nm)
    d1 = math.hypot(p1.x_nm - px, p1.y_nm - py)
    # Reuse existing node if close enough (never reuse IF, JOIN/FAF, or an RF entry tangent)
    if d1 < min_leg_nm and leg_idx <= len(nodes) - 3 and nodes[leg_idx + 1].kind != "RF":
        return trunk, leg_idx
    if d0 < min_leg_nm and leg_idx - 1 >= 1 and nodes[leg_idx].kind != "RF":
        return trunk, leg_idx - 1
    if d0 < min_leg_nm or d1 < min_leg_nm:
        return None
    seg_len = math.hypot(p1.x_nm - p0.x_nm, p1.y_nm - p0.y_nm)
    if seg_len < 1e-6:
        return None
    frac = min(1.0, max(0.0, d0 / seg_len))
    m_node = WaypointNode(px, py, kind="TF", ident=merge_ident)
    new_nodes = tuple(nodes[:leg_idx] + [m_node] + nodes[leg_idx:])
    new_alts = trunk.alt_profile_ft
    if new_alts is not None and len(new_alts) == len(nodes):
        mz = float(new_alts[leg_idx - 1] + frac * (new_alts[leg_idx] - new_alts[leg_idx - 1]))
        new_alts = tuple(list(new_alts[:leg_idx]) + [mz] + list(new_alts[leg_idx:]))
    return dataclasses.replace(trunk, nodes=new_nodes, alt_profile_ft=new_alts), leg_idx


def _find_trunk_merge_point(
    feeder_xy: NDArray[np.float64],
    trunk: ChartBranch,
    *,
    min_leg_nm: float = PROTO_MIN_LEG_NM,
    merge_tol_nm: float = 2.5,
    max_turn_deg: float = 35.0,
) -> tuple[int, float, float] | None:
    """Locate the earliest legal merge point ``(leg_idx, mx, my)`` on ``trunk``'s straight TF legs.

    ``max_turn_deg`` defaults to 35 deg so unfilleted TF-to-TF merges stay within high-speed
    fly-by corridor tolerances (at 275 kt / 15,000 ft, sharper unfilleted turns overshoot the
    corridor).
    """
    nodes = trunk.nodes
    fx0, fy0 = float(feeder_xy[0, 0]), float(feeder_xy[0, 1])
    best_close: tuple[float, int, float, float] | None = None
    best_fallback: tuple[float, int, float, float] | None = None

    for leg_idx in range(1, len(nodes) - 1):
        p0, p1 = nodes[leg_idx - 1], nodes[leg_idx]
        if p1.kind != "TF":
            continue
        vx, vy = p1.x_nm - p0.x_nm, p1.y_nm - p0.y_nm
        seg_len = math.hypot(vx, vy)
        if seg_len < 1e-6:
            continue
        trunk_hdg = math.atan2(vy, vx)
        # Keep the first trunk leg long enough (>= 4 NM) that offset arrivals don't hit
        # a sharp corner immediately after IF.
        min_d_start = max(min_leg_nm, 4.0) if leg_idx == 1 else min_leg_nm
        # Candidate points along this straight leg (including its end node p1 if before JOIN)
        n_steps = max(2, int(math.ceil(seg_len / 1.0)))
        for k in range(1, n_steps + 1):
            t = k / n_steps
            mx = p0.x_nm + t * vx
            my = p0.y_nm + t * vy
            if math.hypot(mx - fx0, my - fy0) < min_leg_nm:
                continue
            d_start = t * seg_len
            d_end = (1.0 - t) * seg_len
            if not (
                (d_start >= min_d_start and d_end >= min_leg_nm)
                or (d_end < 1e-6 and leg_idx <= len(nodes) - 3 and nodes[leg_idx + 1].kind != "RF")
            ):
                continue
            in_hdg = math.atan2(my - fy0, mx - fx0)
            turn = abs(math.degrees(math.remainder(trunk_hdg - in_hdg, math.tau)))
            if turn > max_turn_deg:
                continue
            dists = np.hypot(feeder_xy[:, 0] - mx, feeder_xy[:, 1] - my)
            d_min = float(np.min(dists))
            if d_min <= merge_tol_nm:
                # Earliest point along the feeder that reaches the trunk
                hit_i = int(np.flatnonzero(dists <= merge_tol_nm)[0])
                cand = (float(hit_i), leg_idx, mx, my)
                if best_close is None or cand[0] < best_close[0]:
                    best_close = cand
            elif best_fallback is None or d_min < best_fallback[0]:
                best_fallback = (d_min, leg_idx, mx, my)
    chosen = best_close or best_fallback
    return (chosen[1], chosen[2], chosen[3]) if chosen is not None else None


def _add_multi_entry_feeders(
    branches: list[ChartBranch],
    branch_clusters: dict[str, list[StreamItem]],
    fit_notes: dict[str, str],
    env: TmaEnvironment,
    tg: TransitionGraph,
    rho: Any,
    alt_weight_nm_per_kft: float,
    *,
    entry_capture_nm: float,
    min_leg_nm: float = PROTO_MIN_LEG_NM,
    min_final_nm: float = PROTO_MIN_FINAL_NM,
    max_cas_kt: float = 280.0,
) -> list[ChartBranch]:
    """Split multi-entry trunk clusters into Y-feeders merging onto a shared trunk fix."""
    from mountaincarve.chart.validate import validate_branch

    out = list(branches)
    merge_counter: dict[str, int] = defaultdict(int)
    additions: list[ChartBranch] = []
    for idx, trunk in enumerate(out):
        cl = branch_clusters.get(trunk.branch_id)
        if not cl or len(cl) < 2 or len(trunk.nodes) < 3:
            continue
        if_xy = np.array([trunk.nodes[0].x_nm, trunk.nodes[0].y_nm])
        uncovered = [
            item
            for item in cl
            if float(np.hypot(item[1].xyz[0, 0] - if_xy[0], item[1].xyz[0, 1] - if_xy[1]))
            > entry_capture_nm
        ]
        if not uncovered:
            continue
        rwy_spec = env_runway_spec(env, trunk.runway)
        ci = _select_centerline(uncovered, env.grid, rho, alt_weight_nm_per_kft, runway=rwy_spec)
        f_xyz = _dedup_xyz(np.asarray(uncovered[ci][1].xyz, dtype=float))
        found = _find_trunk_merge_point(f_xyz[:, :2], trunk, min_leg_nm=min_leg_nm)
        if found is None:
            continue
        leg_idx, mx, my = found
        skey = env_stream_key(env, trunk.entry_fix, trunk.runway)
        m_ident = f"{skey}_M{merge_counter[skey]}"
        inserted = _insert_merge_fix_on_trunk(
            trunk, leg_idx, mx, my, m_ident, min_leg_nm=min_leg_nm
        )
        if inserted is None:
            continue
        new_trunk, m_pos = inserted
        feeder_bid = f"{trunk.branch_id}F"
        feeder_if = WaypointNode(
            float(f_xyz[0, 0]), float(f_xyz[0, 1]), kind="IF", ident=f"{feeder_bid}0"
        )
        feeder_nodes = (feeder_if, *new_trunk.nodes[m_pos:])
        feeder_alts = (
            (float(f_xyz[0, 2]), *new_trunk.alt_profile_ft[m_pos:])
            if new_trunk.alt_profile_ft is not None
            else None
        )
        fitted_xyz = _nodes_xyz(feeder_nodes, feeder_alts) if feeder_alts is not None else None
        sup, tsup = _transition_support(fitted_xyz, env.grid, tg) if fitted_xyz is not None else (math.nan, math.nan)
        dev = _max_deviation_nm(fitted_xyz[:, :2], f_xyz[:, :2]) if fitted_xyz is not None else math.nan
        feeder = ChartBranch(
            branch_id=feeder_bid,
            entry_fix=trunk.entry_fix,
            nodes=feeder_nodes,
            support_count=len(uncovered),
            wave_ids=tuple(sorted({wid for wid, _, _ in uncovered})),
            median_delay_s=float(np.median([d for _, _, d in uncovered])),
            alt_profile_ft=feeder_alts,
            transition_support=sup,
            max_dev_nm=dev,
            turn_support=tsup,
            runway=trunk.runway,
        )
        # Accept only if neither the updated trunk nor the new Y-feeder introduces geometry violations
        base_viols = len(
            validate_branch(
                trunk, env, max_cas_kt=max_cas_kt, min_leg_nm=min_leg_nm, min_final_nm=min_final_nm
            )
        )
        new_viols = len(
            validate_branch(
                new_trunk,
                env,
                max_cas_kt=max_cas_kt,
                min_leg_nm=min_leg_nm,
                min_final_nm=min_final_nm,
            )
        )
        feeder_viols = validate_branch(
            feeder, env, max_cas_kt=max_cas_kt, min_leg_nm=min_leg_nm, min_final_nm=min_final_nm
        )
        if new_viols <= base_viols and not feeder_viols:
            out[idx] = new_trunk
            branch_clusters[feeder_bid] = uncovered
            additions.append(feeder)
            merge_counter[skey] += 1
    return out + additions


def _snap_branches_to_trunks(
    branches: tuple[ChartBranch, ...],
    env: TmaEnvironment,
    tg: TransitionGraph,
    *,
    min_leg_nm: float = PROTO_MIN_LEG_NM,
    min_final_nm: float = PROTO_MIN_FINAL_NM,
    max_cas_kt: float = 280.0,
    merge_tol_nm: float = 2.5,
    max_alt_diff_ft: float = 1_000.0,
) -> tuple[ChartBranch, ...]:
    """Snap lower-support converging branches onto shared merge fixes on higher-support trunks."""
    from mountaincarve.chart.validate import validate_branch

    out = list(branches)
    by_stream_idx: dict[tuple[str, str], list[int]] = defaultdict(list)
    for i, br in enumerate(out):
        by_stream_idx[(br.entry_fix, br.runway)].append(i)

    for (fix, rwy_id), idxs in by_stream_idx.items():
        if len(idxs) < 2:
            continue
        skey = env_stream_key(env, fix, rwy_id)
        # Higher-support branches act as trunks for lower-support branches
        ordered = sorted(idxs, key=lambda i: (-out[i].support_count, out[i].branch_id))
        m_count = sum(
            1 for i in idxs for nd in out[i].nodes if nd.ident.startswith(f"{skey}_M")
        )
        for pos_s in range(1, len(ordered)):
            si = ordered[pos_s]
            sec = out[si]
            if len(sec.nodes) < 3:
                continue
            sec_xy, sec_cum = _sample_nodes_xy(sec.nodes, step_nm=0.5)
            sec_alts = (
                np.interp(
                    _cum_length(sec_xy),
                    sec_cum + np.arange(len(sec_cum)) * 1e-9,
                    np.asarray(sec.alt_profile_ft, dtype=float),
                )
                if sec.alt_profile_ft is not None
                else None
            )
            for pos_t in range(pos_s):
                ti = ordered[pos_t]
                trunk = out[ti]
                if trunk.support_count <= sec.support_count or len(trunk.nodes) < 3:
                    continue
                # Skip if already sharing a merge node with this trunk
                trunk_xy_set = {(round(n.x_nm, 2), round(n.y_nm, 2)) for n in trunk.nodes[1:-2]}
                if any((round(n.x_nm, 2), round(n.y_nm, 2)) in trunk_xy_set for n in sec.nodes[1:-2]):
                    break
                trunk_xy, trunk_cum = _sample_nodes_xy(trunk.nodes, step_nm=0.5)
                found = _find_trunk_merge_point(
                    sec_xy, trunk, min_leg_nm=min_leg_nm, merge_tol_nm=merge_tol_nm, max_turn_deg=35.0
                )
                if found is None:
                    continue
                leg_idx, mx, my = found
                # Verify sec actually stays close to trunk after the merge point up to JOIN
                dists_to_m = np.hypot(sec_xy[:, 0] - mx, sec_xy[:, 1] - my)
                hit_i = int(np.argmin(dists_to_m))
                if float(dists_to_m[hit_i]) > merge_tol_nm:
                    continue
                tail_sec = sec_xy[hit_i:]
                if len(tail_sec) < 2:
                    continue
                # Max distance from sec's post-merge tail to trunk polyline
                tail_dev = _max_deviation_nm(tail_sec, trunk_xy)
                if tail_dev > merge_tol_nm + 1.0:
                    continue
                # Check altitude compatibility at merge point
                if sec_alts is not None and trunk.alt_profile_ft is not None:
                    trunk_alts = np.interp(
                        _cum_length(trunk_xy),
                        trunk_cum + np.arange(len(trunk_cum)) * 1e-9,
                        np.asarray(trunk.alt_profile_ft, dtype=float),
                    )
                    t_hit = int(np.argmin(np.hypot(trunk_xy[:, 0] - mx, trunk_xy[:, 1] - my)))
                    if abs(float(sec_alts[hit_i]) - float(trunk_alts[t_hit])) > max_alt_diff_ft:
                        continue
                m_ident = f"{skey}_M{m_count}"
                inserted = _insert_merge_fix_on_trunk(
                    trunk, leg_idx, mx, my, m_ident, min_leg_nm=min_leg_nm
                )
                if inserted is None:
                    continue
                new_trunk, m_pos = inserted
                # Build snapped sec: keep sec's IF (and any upstream TF nodes clearly before M)
                new_sec_nodes = (sec.nodes[0], *new_trunk.nodes[m_pos:])
                new_sec_alts = (
                    (float(sec.alt_profile_ft[0]), *new_trunk.alt_profile_ft[m_pos:])
                    if sec.alt_profile_ft is not None and new_trunk.alt_profile_ft is not None
                    else sec.alt_profile_ft
                )
                snapped = dataclasses.replace(sec, nodes=new_sec_nodes, alt_profile_ft=new_sec_alts)
                base_t_v = len(
                    validate_branch(
                        trunk, env, max_cas_kt=max_cas_kt, min_leg_nm=min_leg_nm, min_final_nm=min_final_nm
                    )
                )
                new_t_v = len(
                    validate_branch(
                        new_trunk, env, max_cas_kt=max_cas_kt, min_leg_nm=min_leg_nm, min_final_nm=min_final_nm
                    )
                )
                base_s_v = len(
                    validate_branch(
                        sec, env, max_cas_kt=max_cas_kt, min_leg_nm=min_leg_nm, min_final_nm=min_final_nm
                    )
                )
                new_s_v = len(
                    validate_branch(
                        snapped, env, max_cas_kt=max_cas_kt, min_leg_nm=min_leg_nm, min_final_nm=min_final_nm
                    )
                )
                if new_t_v <= base_t_v and new_s_v <= base_s_v:
                    out[ti] = new_trunk
                    out[si] = snapped
                    m_count += 1
                    break
    return tuple(out)


_GEOMETRY_VIOLATION_PREFIXES = (
    "structure:",
    "rf_geometry:",
    "rf_radius:",
    "min_leg:",
    "final_alignment:",
    "final_length:",
    "join_angle:",
    "keep_out:",
    "crossing_altitude:",
)


def _strip_geometry_violations(validation: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(m for m in validation if not m.startswith(_GEOMETRY_VIOLATION_PREFIXES))


def _with_geometry_violations(
    chart: ProcedureChart, env: TmaEnvironment, max_cas_kt: float
) -> ProcedureChart:
    """Append geometry-validator violations to ``chart.validation`` (reported, never fatal)."""
    from mountaincarve.chart.validate import validate_chart

    base_validation = _strip_geometry_violations(chart.validation)
    found = validate_chart(chart, env, max_cas_kt=max_cas_kt)
    if not found:
        return dataclasses.replace(chart, validation=base_validation)
    msgs = tuple(f"{v.kind}: {v.branch_id}: {v.detail}" for v in found)
    return dataclasses.replace(chart, validation=base_validation + msgs)


def _nudge_branch_altitude(
    branch: ChartBranch,
    along_nm: float,
    x_nm: float,
    y_nm: float,
    delta_ft: float,
    env: TmaEnvironment,
    *,
    min_leg_nm: float = PROTO_MIN_LEG_NM,
    max_grad_ft_per_nm: float = 280.0,
    max_alt_min_ft: float | None = 8_500.0,
    x_tag: int = 0,
) -> tuple[ChartBranch, float] | None:
    """Apply an altitude restriction on ``branch`` near ``along_nm`` by up to ``delta_ft``.

    Inserts a crossing fix on a straight TF leg when both sub-legs satisfy ``min_leg_nm``;
    otherwise adjusts the nearest interior waypoint. Strictly preserves vertical monotonicity
    against all existing upstream ``alt_max_ft`` and downstream ``alt_min_ft`` windows so
    an impossible climb is never created. Returns ``(updated_branch, achieved_ft)`` where
    ``achieved_ft`` is the signed altitude shift at ``along_nm``, or ``None`` if no flyable
    shift is available.
    """
    from mountaincarve.chart.validate import _sample

    if branch.alt_profile_ft is None or len(branch.alt_profile_ft) != len(branch.nodes):
        return None
    if len(branch.nodes) < 3 or abs(delta_ft) < 1e-6:
        return None

    nodes = list(branch.nodes)
    alts = list(float(z) for z in branch.alt_profile_ft)
    _, node_s = _sample(branch, 0.25, densify=False)
    total_len = float(node_s[-1])
    if total_len <= 1e-6:
        return None

    k = int(np.searchsorted(node_s, along_nm, side="right")) - 1
    k = max(0, min(k, len(nodes) - 2))
    z_curr = float(np.interp(along_nm, node_s, alts))

    # Prefer inserting a dedicated crossing fix on long TF legs so distant legs are untouched.
    can_insert = (
        k + 1 < len(nodes) - 1
        and nodes[k + 1].kind == "TF"
        and (along_nm - float(node_s[k])) >= min_leg_nm + 0.1
        and (float(node_s[k + 1]) - along_nm) >= min_leg_nm + 0.1
    )
    if can_insert:
        x_node = WaypointNode(x_nm, y_nm, kind="TF", ident=f"{branch.branch_id}X{x_tag}")
        nodes.insert(k + 1, x_node)
        alts.insert(k + 1, z_curr)
        new_node_s = np.insert(node_s, k + 1, along_nm)
        t_idx = k + 1
    else:
        candidates = [idx for idx in (k, k + 1) if 1 <= idx <= len(nodes) - 2]
        if not candidates:
            return None
        # Prefer interior fixes upstream of JOIN when both bracket the crossing.
        non_join = [idx for idx in candidates if idx < len(nodes) - 2]
        pool = non_join or candidates
        t_idx = min(pool, key=lambda idx: abs(float(node_s[idx]) - along_nm))
        new_node_s = node_s

    rwy_gate = env_runway_spec(env, getattr(branch, "runway", "")).faf_gate
    entry_alt = alts[0]
    faf_alt = max(alts[-1], float(getattr(rwy_gate, "alt_min_ft", 2500.0)))
    s_t = float(new_node_s[t_idx])
    rem_t = max(0.0, total_len - s_t)

    # Leave deceleration room before the FAF gate when computing maximum flyable floor.
    decel_buf_nm = 1.5
    z_hi = min(entry_alt, faf_alt + max_grad_ft_per_nm * max(0.0, rem_t - decel_buf_nm))
    z_lo = max(faf_alt + 100.0 * min(rem_t, 4.0), entry_alt - 320.0 * s_t)
    # Never cap alt_min_ft above max_alt_min_ft so lower-entering flights (e.g. 9,000 ft) remain flyable.
    if delta_ft > 0.0 and max_alt_min_ft is not None:
        z_hi = min(z_hi, float(max_alt_min_ft))
    # Enforce global vertical monotonicity against all upstream ceilings and downstream floors.
    for m in range(1, t_idx + 1):
        if nodes[m].alt_max_ft is not None:
            z_hi = min(z_hi, float(nodes[m].alt_max_ft))
    for m in range(t_idx, len(nodes) - 1):
        if nodes[m].alt_min_ft is not None:
            z_lo = max(z_lo, float(nodes[m].alt_min_ft))
    if z_hi < z_lo + 50.0:
        return None

    # Compute the node shift needed so interpolated z at along_nm moves by delta_ft.
    if can_insert or abs(float(new_node_s[t_idx]) - along_nm) < 1e-6:
        weight = 1.0
    else:
        seg_len = max(float(new_node_s[k + 1] - new_node_s[k]), 1e-6)
        weight = (
            (float(new_node_s[k + 1]) - along_nm) / seg_len
            if t_idx == k
            else (along_nm - float(new_node_s[k])) / seg_len
        )
        weight = max(weight, 0.25)

    target_node_z = alts[t_idx] + delta_ft / weight
    if delta_ft > 0.0:
        target_node_z = math.ceil(target_node_z / 100.0) * 100.0
    else:
        target_node_z = math.floor(target_node_z / 100.0) * 100.0
    z_new = float(np.clip(target_node_z, z_lo, z_hi))
    if (delta_ft > 0.0 and z_new <= alts[t_idx] + 25.0) or (
        delta_ft < 0.0 and z_new >= alts[t_idx] - 25.0
    ):
        return None

    nd = nodes[t_idx]
    alts[t_idx] = z_new
    if delta_ft > 0.0:
        new_min = max(float(nd.alt_min_ft), z_new) if nd.alt_min_ft is not None else z_new
        if nd.alt_max_ft is not None and new_min > nd.alt_max_ft:
            return None
        nodes[t_idx] = dataclasses.replace(nd, alt_min_ft=new_min)
        for m in range(1, t_idx):
            if alts[m] < z_new:
                if nodes[m].alt_max_ft is not None and z_new > float(nodes[m].alt_max_ft):
                    return None
                alts[m] = min(z_new, entry_alt)
                prev_min = nodes[m].alt_min_ft
                nodes[m] = dataclasses.replace(
                    nodes[m],
                    alt_min_ft=max(float(prev_min), alts[m]) if prev_min is not None else alts[m],
                )
    else:
        new_max = min(float(nd.alt_max_ft), z_new) if nd.alt_max_ft is not None else z_new
        if nd.alt_min_ft is not None and new_max < nd.alt_min_ft:
            return None
        nodes[t_idx] = dataclasses.replace(nd, alt_max_ft=new_max)
        for m in range(t_idx + 1, len(nodes) - 1):
            if alts[m] > z_new:
                if nodes[m].alt_min_ft is not None and z_new < float(nodes[m].alt_min_ft):
                    return None
                alts[m] = max(z_new, faf_alt)
                prev_max = nodes[m].alt_max_ft
                nodes[m] = dataclasses.replace(
                    nodes[m],
                    alt_max_ft=min(float(prev_max), alts[m]) if prev_max is not None else alts[m],
                )

    z_after = float(np.interp(along_nm, new_node_s, alts))
    achieved = z_after - z_curr
    if abs(achieved) < 25.0:
        return None
    updated = dataclasses.replace(branch, nodes=tuple(nodes), alt_profile_ft=tuple(alts))
    return updated, achieved


def _branch_probe_metrics(
    branch: ChartBranch,
    env: TmaEnvironment,
    sim: StrangetideSimulator,
    *,
    wind: WindSpec | None = None,
    min_entry_alt_ft: float = 9_000.0,
    max_entry_alt_ft: float = 15_000.0,
) -> tuple[tuple[int, float, float], tuple[int, float, float]]:
    """Simulate low- and high-altitude extremal entry probes across ``CHART_CAS_OPTIONS_KT``.

    Returns ``((low_ok, low_span_s, low_fuel_kg), (high_ok, high_span_s, high_fuel_kg))``.
    """
    from mountaincarve.chart.sequencer import CHART_CAS_OPTIONS_KT
    from mountaincarve.env import ArrivalFlight, WindSpec, check_faf_gate, check_keep_outs

    if0 = branch.nodes[0]
    rwy = env_runway_spec(env, getattr(branch, "runway", ""))
    w_spec = wind or WindSpec(from_deg=200.0, speed_kt=12.0)
    probes = (
        ArrivalFlight(
            flight_id=f"_probe_lo_{branch.branch_id}",
            entry_fix=branch.entry_fix,
            entry_time_s=0.0,
            entry_x_nm=if0.x_nm,
            entry_y_nm=if0.y_nm,
            entry_alt_ft=float(min_entry_alt_ft),
            entry_cas_kt=240.0 if min_entry_alt_ft <= 10_050.0 else 260.0,
            wake="M",
            runway=getattr(branch, "runway", ""),
        ),
        ArrivalFlight(
            flight_id=f"_probe_hi_{branch.branch_id}",
            entry_fix=branch.entry_fix,
            entry_time_s=0.0,
            entry_x_nm=if0.x_nm,
            entry_y_nm=if0.y_nm,
            entry_alt_ft=float(max_entry_alt_ft),
            entry_cas_kt=270.0,
            wake="M",
            runway=getattr(branch, "runway", ""),
        ),
    )
    specs = [(p, branch.nodes, float(cas), w_spec, 0, False) for p in probes for cas in CHART_CAS_OPTIONS_KT]
    trajs = sim.simulate_nodes_batch(specs)
    n_cas = len(CHART_CAS_OPTIONS_KT)
    out: list[tuple[int, float, float]] = []
    for p_idx in range(2):
        ok_trajs = []
        for tr in trajs[p_idx * n_cas : (p_idx + 1) * n_cas]:
            if (
                tr.strangetide_feasible
                and tr.reached_gate
                and not check_faf_gate(tr, rwy.faf_gate, runway=rwy)
                and not check_keep_outs(tr, env.keep_outs)
            ):
                ok_trajs.append(tr)
        n_ok = len(ok_trajs)
        span = (
            max(t.faf_time_s for t in ok_trajs) - min(t.faf_time_s for t in ok_trajs)
            if n_ok >= 2
            else 0.0
        )
        fuel = float(np.mean([t.fuel_kg for t in ok_trajs])) if n_ok > 0 else math.inf
        out.append((n_ok, span, fuel))
    return (out[0], out[1])


def _branch_probe_ok(
    old_metrics: tuple[tuple[int, float, float], tuple[int, float, float]],
    new_metrics: tuple[tuple[int, float, float], tuple[int, float, float]],
) -> bool:
    """True if ``new_metrics`` preserves flyable CAS levers, timing span, and fuel envelope."""
    for (old_ok, old_span, old_fuel), (new_ok, new_span, new_fuel) in zip(
        old_metrics, new_metrics, strict=True
    ):
        if old_ok >= 3:
            if new_ok < max(2, math.ceil(0.6 * old_ok)):
                return False
        elif old_ok >= 1 and new_ok < old_ok:
            return False
        if old_span >= 40.0 and new_span < 0.50 * old_span:
            return False
        if math.isfinite(old_fuel) and old_fuel > 0.0 and new_fuel > 1.25 * old_fuel:
            return False
    return True


def deconflict_crossing_altitudes(
    chart: ProcedureChart,
    env: TmaEnvironment,
    *,
    margin_ft: float = 150.0,
    max_iters: int | None = None,
    max_cas_kt: float = 280.0,
    min_leg_nm: float = PROTO_MIN_LEG_NM,
    max_alt_min_ft: float | None = 8_500.0,
    sim: StrangetideSimulator | None = None,
    waves: Sequence[ArrivalWave] | None = None,
    seq_config: ChartSequencerConfig | None = None,
    max_degradation_frac: float = 0.15,
) -> ProcedureChart:
    """Resolve ``crossing_altitude`` violations by publishing waypoint altitude windows.

    Iteratively finds lateral crossings with ``< env.vertical_sep_ft`` separation and tries
    coordinated over/under altitude windows (preferring lower-support branches and branches
    with more remaining distance to FAF on top). When ``sim`` is provided, every candidate
    edit is gated by extremal low/high entry flyability probes (preserving CAS lever count,
    timing authority, and fuel envelope). When ``waves`` is also provided, edits are
    additionally replay-gated so no previously feasible training wave loses chart-only
    completion and ops-cost degradation stays bounded. Re-validates the resulting chart.
    """
    from mountaincarve.chart.sequencer import ChartSequencerConfig, solve_wave_on_chart
    from mountaincarve.chart.validate import (
        _MERGE_TOL_NM,
        _at,
        _crossings,
        _rf_ok,
        _sample,
        validate_branch,
    )

    branches = list(chart.branches)
    n_iters = max_iters if max_iters is not None else max(40, 5 * len(branches))
    target_sep = float(env.vertical_sep_ft) + float(margin_ft)
    x_tags: Counter[str] = Counter()
    # Skip individual unresolvable crossings (not entire branch pairs, since two branches can
    # cross once near entry and again mid-approach).
    skipped: set[tuple[int, int, int, int]] = set()

    # Optional Strangetide probe cache & training-wave replay baseline
    probe_cache: dict[tuple[str, tuple[WaypointNode, ...]], tuple[tuple[int, float, float], tuple[int, float, float]]] = {}
    probe_wind = waves[0].wind if waves else None

    def _get_probe(br: ChartBranch):
        assert sim is not None
        key = (br.branch_id, br.nodes)
        m = probe_cache.get(key)
        if m is None:
            m = _branch_probe_metrics(br, env, sim, wind=probe_wind)
            probe_cache[key] = m
        return m

    orig_probes: dict[int, tuple[tuple[int, float, float], tuple[int, float, float]]] = {}
    if sim is not None:
        for bi, br in enumerate(branches):
            orig_probes[bi] = _get_probe(br)

    replay_cfg = seq_config or ChartSequencerConfig(turn_in_mode="turn_in_node", beam_width=2, cps=2)
    wave_list = list(waves) if (sim is not None and waves) else []
    wave_streams: dict[str, set[str]] = {}
    orig_wave_ok: dict[str, bool] = {}
    orig_wave_cost: dict[str, float] = {}
    orig_wave_branches: dict[str, set[str]] = {}
    if wave_list and sim is not None:
        for w in wave_list:
            wave_streams[w.wave_id] = {env_stream_key(env, f.entry_fix, f.runway) for f in w.flights}
            sol = solve_wave_on_chart(w, chart, env, sim, config=replay_cfg)
            orig_wave_ok[w.wave_id] = sol.chart_only_feasible
            orig_wave_cost[w.wave_id] = sol.j_ops
            orig_wave_branches[w.wave_id] = set(sol.assigned_branches.values())

    def _crossing_sep_after(
        br_a: ChartBranch, along_a: float, br_b: ChartBranch, along_b: float
    ) -> float:
        if br_a.alt_profile_ft is None or br_b.alt_profile_ft is None:
            return 0.0
        _, sa = _sample(br_a, 0.25, densify=False)
        _, sb = _sample(br_b, 0.25, densify=False)
        za_new = float(np.interp(along_a, sa, np.asarray(br_a.alt_profile_ft, dtype=float)))
        zb_new = float(np.interp(along_b, sb, np.asarray(br_b.alt_profile_ft, dtype=float)))
        return abs(za_new - zb_new)

    def _passes_gates(cand_map: dict[int, ChartBranch]) -> bool:
        # 1. Branch geometry validation
        for idx, cand_br in cand_map.items():
            if len(validate_branch(cand_br, env, max_cas_kt=max_cas_kt, min_leg_nm=min_leg_nm)) > len(
                validate_branch(branches[idx], env, max_cas_kt=max_cas_kt, min_leg_nm=min_leg_nm)
            ):
                return False
        # 2. Fast extremal-altitude Strangetide lever/span/fuel probe
        if sim is not None:
            for idx, cand_br in cand_map.items():
                if not _branch_probe_ok(orig_probes[idx], _get_probe(cand_br)):
                    return False
        # 3. Training-wave replay gate (no loss of chart-only completion, bounded ops cost)
        if wave_list and sim is not None:
            touched = {
                env_stream_key(env, cand_br.entry_fix, cand_br.runway)
                for cand_br in cand_map.values()
            }
            touched_ids = {cand_br.branch_id for cand_br in cand_map.values()}
            affected = [
                w for w in wave_list if orig_wave_ok.get(w.wave_id, False) and (wave_streams[w.wave_id] & touched)
            ]
            # Fail fast: check waves that actually used the edited branch(es) and burst waves first.
            affected.sort(
                key=lambda w: (
                    0 if (orig_wave_branches.get(w.wave_id, set()) & touched_ids) else 1,
                    0 if w.kind == "burst" else 1,
                )
            )
            if affected:
                cand_branches = list(branches)
                for idx, cand_br in cand_map.items():
                    cand_branches[idx] = cand_br
                cand_chart = dataclasses.replace(chart, branches=tuple(cand_branches))
                old_costs: list[float] = []
                new_costs: list[float] = []
                for w in affected:
                    sol = solve_wave_on_chart(w, cand_chart, env, sim, config=replay_cfg)
                    if not sol.chart_only_feasible:
                        return False
                    c0 = orig_wave_cost[w.wave_id]
                    c1 = sol.j_ops
                    if c0 > 1e-6 and (c1 - c0) / c0 > max_degradation_frac:
                        return False
                    old_costs.append(c0)
                    new_costs.append(c1)
                if old_costs and sum(old_costs) > 1e-6:
                    if (sum(new_costs) - sum(old_costs)) / sum(old_costs) > min(0.10, max_degradation_frac):
                        return False
        return True

    def _try_orientation(
        hi_idx: int,
        hi_along: float,
        hi_z: float,
        lo_idx: int,
        lo_along: float,
        lo_z: float,
        x: float,
        y: float,
        sep_now: float,
    ) -> tuple[dict[int, ChartBranch], float] | None:
        """Try resolving crossing with ``hi_idx`` above ``lo_idx``; returns ``(edits, new_sep)``."""
        need = target_sep - (hi_z - lo_z)
        if need <= 25.0:
            return None
        # Candidate move sequences: single-branch first (lower support preferred), then coordinated split.
        plans: list[list[tuple[int, float, float]]] = []
        hi_sup = branches[hi_idx].support_count
        lo_sup = branches[lo_idx].support_count
        hi_would_exceed = max_alt_min_ft is not None and (hi_z + need) > float(max_alt_min_ft)
        if hi_would_exceed or lo_sup <= hi_sup:
            plans.append([(lo_idx, lo_along, -need)])
            plans.append([(hi_idx, hi_along, +need)])
        else:
            plans.append([(hi_idx, hi_along, +need)])
            plans.append([(lo_idx, lo_along, -need)])
        # Coordinated split across both branches
        plans.append([(lo_idx, lo_along, -0.5 * need), (hi_idx, hi_along, +0.5 * need)])
        plans.append([(lo_idx, lo_along, -need), (hi_idx, hi_along, +need)])

        best_partial: tuple[dict[int, ChartBranch], float] | None = None
        seen_cands: set[tuple[tuple[int, tuple[WaypointNode, ...]], ...]] = set()
        for plan in plans:
            cand_map: dict[int, ChartBranch] = {}
            rem_need = need
            ok_plan = True
            for idx, along, signed_req in plan:
                if rem_need <= 25.0:
                    break
                req = math.copysign(min(abs(signed_req), rem_need), signed_req)
                res = _nudge_branch_altitude(
                    branches[idx],
                    along,
                    x,
                    y,
                    req,
                    env,
                    min_leg_nm=min_leg_nm,
                    max_alt_min_ft=max_alt_min_ft,
                    x_tag=x_tags[branches[idx].branch_id],
                )
                if res is None:
                    if len(plan) == 1:
                        ok_plan = False
                        break
                    continue
                cand_br, achieved = res
                cand_map[idx] = cand_br
                rem_need = max(0.0, rem_need - abs(achieved))
            if not ok_plan or not cand_map:
                continue
            sig = tuple(sorted((idx, br.nodes) for idx, br in cand_map.items()))
            if sig in seen_cands:
                continue
            seen_cands.add(sig)
            br_hi = cand_map.get(hi_idx, branches[hi_idx])
            br_lo = cand_map.get(lo_idx, branches[lo_idx])
            sep_after = _crossing_sep_after(br_hi, hi_along, br_lo, lo_along)
            if sep_after <= sep_now + 100.0:
                continue
            if not _passes_gates(cand_map):
                continue
            if sep_after >= float(env.vertical_sep_ft) - 1e-6:
                return cand_map, sep_after
            if best_partial is None or sep_after > best_partial[1]:
                best_partial = (cand_map, sep_after)
        return best_partial

    for _ in range(n_iters):
        sampled = []
        for br in branches:
            if len(br.nodes) < 2 or br.alt_profile_ft is None:
                sampled.append(None)
                continue
            pts, node_s = _sample(br, 0.25, densify=False)
            cum = np.concatenate([[0.0], np.cumsum(np.hypot(*np.diff(pts, axis=0).T))])
            sampled.append((pts, cum, node_s, np.asarray(br.alt_profile_ft, dtype=float)))

        worst: tuple[float, int, int, float, float, float, float, float, float, float, float] | None = None
        for i in range(len(branches)):
            for j in range(i + 1, len(branches)):
                if sampled[i] is None or sampled[j] is None:
                    continue
                pa, ca, sa, alt_a = sampled[i]
                pb, cb, sb, alt_b = sampled[j]
                fixes_a = np.array([(nd.x_nm, nd.y_nm) for nd in branches[i].nodes], dtype=float)
                fixes_b = np.array([(nd.x_nm, nd.y_nm) for nd in branches[j].nodes], dtype=float)
                same_rwy = env_same_runway(env, branches[i].runway, branches[j].runway)
                rwy_spec = env_runway_spec(env, branches[i].runway) if same_rwy else None
                for x, y, ia, ib in _crossings(pa, pb):
                    ckey = (i, j, int(round(x)), int(round(y)))
                    if ckey in skipped:
                        continue
                    if same_rwy and rwy_spec is not None:
                        lx, ly = rwy_spec.to_local(x, y)
                        if lx >= -(float(rwy_spec.faf_gate.min_stabilized_nm) + 0.5) and abs(ly) <= 1.0:
                            continue
                    along_a, along_b = _at(pa, ca, ia), _at(pb, cb, ib)
                    leg_a = branches[i].nodes[np.searchsorted(sa, along_a)]
                    leg_b = branches[j].nodes[np.searchsorted(sb, along_b)]
                    if (
                        _rf_ok(leg_a)
                        and _rf_ok(leg_b)
                        and leg_a.turn_left == leg_b.turn_left
                        and abs(leg_a.center_x_nm - leg_b.center_x_nm) < 1e-9
                        and abs(leg_a.center_y_nm - leg_b.center_y_nm) < 1e-9
                        and abs(leg_a.radius_nm - leg_b.radius_nm) < 1e-9
                    ):
                        continue
                    xy = np.array([x, y])
                    if (
                        np.min(np.hypot(*(fixes_a - xy).T)) < _MERGE_TOL_NM
                        and np.min(np.hypot(*(fixes_b - xy).T)) < _MERGE_TOL_NM
                    ):
                        continue
                    za = float(np.interp(along_a, sa, alt_a))
                    zb = float(np.interp(along_b, sb, alt_b))
                    sep = abs(za - zb)
                    if sep < env.vertical_sep_ft:
                        if worst is None or sep < worst[0]:
                            rem_a = float(sa[-1]) - along_a
                            rem_b = float(sb[-1]) - along_b
                            worst = (sep, i, j, x, y, along_a, along_b, za, zb, rem_a, rem_b)

        if worst is None:
            break

        sep, i, j, x, y, along_a, along_b, za, zb, rem_a, rem_b = worst
        # Choose preferred over/under orientation: natural order when already separated > 250 ft,
        # otherwise put the branch with more remaining distance to FAF on top (more descent room).
        if sep > 250.0:
            i_over_j_first = za >= zb
        else:
            i_over_j_first = rem_a >= rem_b

        orientations = (
            [(i, along_a, za, j, along_b, zb), (j, along_b, zb, i, along_a, za)]
            if i_over_j_first
            else [(j, along_b, zb, i, along_a, za), (i, along_a, za, j, along_b, zb)]
        )

        chosen: tuple[dict[int, ChartBranch], float] | None = None
        for hi_idx, hi_along, hi_z, lo_idx, lo_along, lo_z in orientations:
            cand = _try_orientation(hi_idx, hi_along, hi_z, lo_idx, lo_along, lo_z, x, y, sep)
            if cand is None:
                continue
            if cand[1] >= float(env.vertical_sep_ft) - 1e-6:
                chosen = cand
                break
            if chosen is None or cand[1] > chosen[1]:
                chosen = cand

        if chosen is not None:
            cand_map, _ = chosen
            for idx, cand_br in cand_map.items():
                if len(cand_br.nodes) > len(branches[idx].nodes):
                    x_tags[branches[idx].branch_id] += 1
                branches[idx] = cand_br
        else:
            skipped.add((i, j, int(round(x)), int(round(y))))

    updated = dataclasses.replace(chart, branches=tuple(branches))
    return _with_geometry_violations(updated, env, max_cas_kt)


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
    deconflict_crossings: bool = True,
) -> ProcedureChart:
    """Extract a transition-preserving discrete chart from converged Phase 1 solutions."""
    tg = TransitionGraph()
    by_stream: dict[tuple[str, str], list[StreamItem]] = defaultdict(list)
    waves_by_id = {w.wave_id: w for w in phase1.waves}

    for wid in phase1.feasible_wave_ids:
        sol = phase1.solutions[wid]
        wave = waves_by_id[wid]
        noms = sim.get_wave_nominals(wave)
        for f in wave.flights:
            tr = sol.trajectories[f.flight_id]
            tg.add_trajectory(tr.xyz, env.grid)
            delay = max(0.0, tr.faf_time_s - noms[f.flight_id].t_nom_s)
            rwy_id = f.runway if env_is_multi_runway(env) else ""
            by_stream[(f.entry_fix, rwy_id)].append((wid, tr, delay))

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

    kept_by_stream: dict[tuple[str, str], list[list[StreamItem]]] = {}
    overflow_by_stream: dict[tuple[str, str], list[list[StreamItem]]] = {}
    branches: list[ChartBranch] = []
    fit_notes: dict[str, str] = {}
    branch_clusters: dict[str, list[StreamItem]] = {}
    branch_stream_meta: dict[str, tuple[str, str]] = {}
    unassigned: list[UnassignedFlight] = []
    unassigned_notes: list[str] = []

    for entry_fix, rwy_id in sorted(by_stream):
        stream_id = env_stream_key(env, entry_fix, rwy_id)
        rwy_spec = env_runway_spec(env, rwy_id)
        kept, overflow = _cluster_stream_with_overflow(
            by_stream[(entry_fix, rwy_id)], cluster_tol_nm, max_branches_per_stream, w
        )
        kept_by_stream[(entry_fix, rwy_id)] = kept
        overflow_by_stream[(entry_fix, rwy_id)] = overflow
        for cl in overflow:
            unassigned.extend(
                UnassignedFlight(wid, tr.flight_id, entry_fix, runway=rwy_id) for wid, tr, _ in cl
            )
        if overflow:
            n_fl = sum(len(c) for c in overflow)
            unassigned_notes.append(
                f"{stream_id}: {len(overflow)} cluster(s) / {n_fl} flight(s) unassigned "
                f"(more than {max_branches_per_stream} clusters)"
            )
        selected = _select_cluster_representatives(
            kept, by_stream[(entry_fix, rwy_id)], env.grid, phase1.rho, w, capture_nm, runway=rwy_spec
        )
        for bi, cl in enumerate(kept):
            bid = f"{stream_id}_B{bi}"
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
                runway=rwy_id,
            )
            if note is not None:
                fit_notes[bid] = note
            branch_clusters[bid] = cl
            branch_stream_meta[bid] = (entry_fix, rwy_id)
            branches.append(br)

    if capture_nm is not None and branches:
        branches = _add_multi_entry_feeders(
            branches,
            branch_clusters,
            fit_notes,
            env,
            tg,
            phase1.rho,
            w,
            entry_capture_nm=capture_nm,
            min_leg_nm=PROTO_MIN_LEG_NM,
            min_final_nm=min_final,
            max_cas_kt=max_cas_kt,
        )

    chart = ProcedureChart(
        name=name,
        branches=tuple(branches),
        transition_graph=tg,
        unassigned=tuple(unassigned),
        validation=tuple(unassigned_notes + [fit_notes[b.branch_id] for b in branches if b.branch_id in fit_notes]),
    )

    if not replay_prune or not branches:
        out = _with_geometry_violations(chart, env, max_cas_kt)
        return (
            deconflict_crossing_altitudes(out, env, max_cas_kt=max_cas_kt)
            if deconflict_crossings
            else out
        )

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
            for entry_fix, rwy_id in sorted(overflow_by_stream):
                overflow = overflow_by_stream[(entry_fix, rwy_id)]
                if not overflow:
                    continue
                stream_id = env_stream_key(env, entry_fix, rwy_id)
                rwy_spec = env_runway_spec(env, rwy_id)
                offset = len(kept_by_stream[(entry_fix, rwy_id)])
                selected = _select_cluster_representatives(
                    overflow,
                    by_stream[(entry_fix, rwy_id)],
                    env.grid,
                    phase1.rho,
                    w,
                    capture_nm,
                    runway=rwy_spec,
                )
                for oi, cl in enumerate(overflow):
                    bid = f"{stream_id}_B{offset + oi}"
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
                        runway=rwy_id,
                    )
                    if note is not None:
                        extra_notes[bid] = note
                    extra_clusters[bid] = cl
                    branch_stream_meta[bid] = (entry_fix, rwy_id)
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
        stream_totals={k: len(items) for k, items in by_stream.items()},
        env=env,
        sim=sim,
        config=cfg,
        solve=solve_wave_on_chart,
        rare_frac=rare_frac,
        max_degradation_frac=max_degradation_frac,
    )

    broken_ids: set[str] = set()
    if any(
        len(chart.branches_for(fix, rwy_id or None)) > max_branches_per_stream
        for fix, rwy_id in by_stream
    ):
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
        fix, rwy_id = branch_stream_meta.get(bid, (bid.rsplit("_B", 1)[0], ""))
        for wid, tr, _ in branch_clusters.get(bid, ()):
            final_unassigned.append(UnassignedFlight(wid, tr.flight_id, fix, runway=rwy_id))

    final_notes: list[str] = []
    if final_unassigned:
        by_fix_un: dict[str, list[UnassignedFlight]] = defaultdict(list)
        for u in final_unassigned:
            by_fix_un[env_stream_key(env, u.entry_fix, u.runway)].append(u)
        for fix in sorted(by_fix_un):
            final_notes.append(
                f"{fix}: {len(by_fix_un[fix])} flight(s) unassigned "
                f"(exceeded {max_branches_per_stream} branches/stream)"
            )
    for b in chart.branches:
        if b.branch_id in fit_notes:
            final_notes.append(fit_notes[b.branch_id])

    snapped_branches = _snap_branches_to_trunks(
        chart.branches,
        env,
        tg,
        min_leg_nm=PROTO_MIN_LEG_NM,
        min_final_nm=min_final,
        max_cas_kt=max_cas_kt,
    )
    # Remove any merge waypoint ident (*_M*) that is no longer shared by >= 2 retained branches
    ident_counts = Counter(nd.ident for b in snapped_branches for nd in b.nodes if "_M" in nd.ident)
    cleaned_branches: list[ChartBranch] = []
    for b in snapped_branches:
        keep_idx = [
            i
            for i, nd in enumerate(b.nodes)
            if not ("_M" in nd.ident and ident_counts[nd.ident] < 2)
        ]
        if len(keep_idx) < len(b.nodes):
            new_nodes = tuple(b.nodes[i] for i in keep_idx)
            new_alts = (
                tuple(b.alt_profile_ft[i] for i in keep_idx)
                if b.alt_profile_ft is not None
                else None
            )
            cleaned_branches.append(dataclasses.replace(b, nodes=new_nodes, alt_profile_ft=new_alts))
        else:
            cleaned_branches.append(b)
    pruned = ProcedureChart(
        name=chart.name,
        branches=tuple(cleaned_branches),
        transition_graph=tg,
        pruning_log=tuple(log),
        unassigned=tuple(final_unassigned),
        validation=tuple(final_notes),
    )
    out = _with_geometry_violations(pruned, env, max_cas_kt)
    if not deconflict_crossings:
        return out
    real_sim = sim if hasattr(sim, "simulate_nodes_batch") else None
    deconflict_waves = [waves_by_id[wid] for wid in phase1.feasible_wave_ids] if real_sim is not None else None
    return deconflict_crossing_altitudes(
        out,
        env,
        max_cas_kt=max_cas_kt,
        sim=real_sim,
        waves=deconflict_waves,
        seq_config=cfg,
    )
