"""Route-graph Phase 2 extraction (plan §4.2): shared nodes and edges, base routes only.

``extract_chart`` (``chart/extract.py``) fits one complete IF -> FAF polyline per trajectory
cluster, so delay-absorbing variants and per-runway copies of one corridor become separate
branches. This module builds the chart the other way round:

1. **Coverage first.** Every required ``(entry_fix, runway)`` pair gets a route obligation,
   including pairs never seen in training. Broad entry sectors are covered by entry gates.
2. **Base routes are rebuilt**, not picked from observed flights: gate -> shortest tangent/RF
   join onto the final (the Phase 1 base route of an empty ``EditChain``).
3. **Sharing is decided on all routes together** with one hysteresis band for "the same
   segment": routes from one gate share a trunk until they must diverge toward their runways
   (prefix), converging routes to one runway join at a merge fix (suffix), and routes on one
   turn circle share its arc nodes. Finals are locked to their runway.
4. **Delay absorption is an explicit charted element** per itinerary (trombone, dogleg, or a
   bounded racetrack hold as overflow), flown through ``StretchVariant`` levers, and kept
   only where training replay needs it.

The result is a ``RouteGraph`` (nodes, edges, itineraries) compiled to ``ChartBranch`` views so
the chart sequencer, validator and monitor keep working unchanged.
"""

from __future__ import annotations

import dataclasses
import itertools
import math
import re
from collections import Counter, defaultdict
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import numpy as np
from numpy.typing import NDArray

from mountaincarve.chart.extract import (
    PROTO_MIN_FINAL_NM,
    PROTO_MIN_LEG_NM,
    ChartBranch,
    ProcedureChart,
    PruningDecision,
    StretchVariant,
    TransitionGraph,
    UnassignedFlight,
    WaveReplayRecord,
    _branch_probe_metrics,
    _branch_probe_ok,
    _node_altitudes,
    _nodes_xyz,
    _sample_nodes_xy,
    _transition_support,
    _with_geometry_violations,
)
from mountaincarve.env import (
    ArrivalFlight,
    ArrivalWave,
    RunwaySpec,
    TmaEnvironment,
    Trajectory4D,
    WindSpec,
    check_faf_gate,
    check_keep_outs,
    env_is_multi_runway,
    env_runway_spec,
    env_stream_key,
)
from mountaincarve.inner.grammar import Dogleg
from mountaincarve.inner.simulator import (
    StrangetideSimulator,
    WaypointNode,
    filleted_approach,
    leg_length_nm,
    min_turn_radius_nm,
    tangent_final,
)
from mountaincarve.outer.phase1 import Phase1Result

if TYPE_CHECKING:
    from mountaincarve.chart.sequencer import ChartSequencerConfig

XY = tuple[float, float]
RouteKey = tuple[str, str]  # (gate ident, runway ident)

PROBE_CAS_KT: tuple[float, ...] = (240.0, 220.0, 260.0, 200.0, 280.0)
MAX_RF_SWEEP_RAD = math.radians(150.0)  # Strangetide flies the short oriented arc between fixes


@dataclass(frozen=True)
class RouteGraphConfig:
    """Tolerances and switches of the route-graph extraction.

    The "same segment" band is a hysteresis: a match starts within ``match_start_nm`` /
    ``match_start_deg`` sustained for ``match_min_run_nm``, continues through excursions up to
    ``match_keep_nm`` / ``match_keep_deg``, and ends after ``match_break_nm`` continuously
    outside. ``match_keep_nm`` is the lateral separation minimum (two routes closer than that
    at one level cannot be used independently), ``match_start_nm`` is the Phase 1 grid cell.
    These values are untested beyond the KDFW scaling runs; calibrate, then freeze.
    """

    match_start_nm: float = 2.0
    match_start_deg: float = 20.0
    match_min_run_nm: float = 5.0
    match_keep_nm: float = 3.0
    match_keep_deg: float = 25.0
    match_break_nm: float = 2.5
    sample_step_nm: float = 0.5
    # Geometry
    max_cas_kt: float = 280.0
    rf_alt_ft: float = 8_000.0
    radius_factor: float = 1.25
    min_leg_nm: float = PROTO_MIN_LEG_NM
    min_first_leg_nm: float = 4.0
    max_diverge_turn_deg: float = 20.0
    merge_turn_deg: tuple[float, float] = (15.0, 35.0)
    max_merge_detour_frac: float = 0.08
    join_ladder_nm: tuple[float, ...] = (0.0, 2.0, 4.0)
    # Coverage
    cover_all_pairs: bool = True
    gate_cover_frac: float = 0.8  # of the sequencer's entry_capture_nm
    max_gates_per_entry: int = 3
    # Delay elements
    stretch: bool = True
    stretch_steps: int = 4
    stretch_delay_quantile: float = 0.9
    stretch_min_delay_s: float = 30.0
    stretch_gs_nm_per_s: float = 0.064  # ~230 kt ground speed
    stretch_max_extra_nm: float = 22.0
    # Where the delay goes. "evidence": stretch legs per entry fix, aimed at where the delayed
    # Phase 1 tracks left their direct route. "rule": a trombone when the turn onto final sweeps
    # at least ``trombone_min_sweep_deg``, otherwise a dogleg on the longest leg. An entry fix
    # without usable evidence falls back to the rule.
    delay_fit: str = "evidence"
    stretch_legs_per_entry: int = 1
    stretch_leg_tol_deg: float = 10.0  # half-width of one cluster of delay bearings
    stretch_leg_lead_share: float = 0.2  # of the absorbed track, for the first leg
    stretch_leg_min_share: float = 0.2  # ... and for a second one
    stretch_leg_min_dev_nm: float = 3.0  # a track this far off its direct route left it
    stretch_leg_min_extra_nm: float = 1.0
    # A leg that leaves the gate further than this off the base course starts with a charted
    # turn from that course (the simulator rejects a sharper kink at the entry).
    stretch_leg_max_first_turn_deg: float = 30.0
    trombone_min_sweep_deg: float = 75.0
    trombone_max_ext_nm: float = 12.0
    dogleg_min_leg_nm: float = 12.0
    dogleg_max_turn_deg: float = 45.0
    hold: bool = True
    hold_circuits: tuple[int, ...] = (1,)
    hold_cas_kt: float = 230.0
    hold_outbound_nm: float = 3.0
    # Turn-on altitude tiers: parallel runways alternate low / high so that simultaneous
    # turn-ons to neighbouring finals are vertically separated until established.
    turn_on_tiers: bool = True
    tier_join_ceiling_ft: float = 3_500.0  # low tier at JOIN
    tier_slope_ft_per_nm: float = 250.0  # window slope against track distance before JOIN
    tier_margin_ft: float = 100.0  # on top of the vertical separation minimum
    tier_max_floor_ft: float = 8_500.0  # low-entering flights must still reach the high tier
    # Replay gating of delay elements: holds are published only where they recover a training
    # wave. Dropping stretch elements that training replay does not need is opt-in: it removed
    # little geometry on the KDFW north triple and cost a held-out completion.
    replay_gate: bool = True
    prune_delay_elements: bool = False
    max_degradation_frac: float = 0.10


# ---------------------------------------------------------------------------
# Graph data model
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class GraphNode:
    """One charted fix. ``role``: entry | diverge | merge | tangent | arc | join | faf | fix."""

    ident: str
    x_nm: float
    y_nm: float
    role: str
    alt_ft: float = math.nan


@dataclass(frozen=True)
class GraphEdge:
    """One charted leg ``tail -> head``, drawn and counted once however many routes use it."""

    edge_id: str
    tail: str
    head: str
    kind: str  # "TF" | "RF"
    length_nm: float
    itineraries: tuple[str, ...]
    support: int


@dataclass(frozen=True)
class Itinerary:
    """The ordered edges one ``(entry gate, runway)`` stream flies; compiled to a branch."""

    itinerary_id: str
    entry_fix: str
    runway: str
    gate: str
    node_ids: tuple[str, ...]
    edge_ids: tuple[str, ...]
    support_count: int
    observed: bool  # False: coverage-only route for a pair never seen in training
    length_nm: float


@dataclass(frozen=True)
class DelayElement:
    """One piece of charted delay geometry and the itineraries that may fly it."""

    element_id: str
    itinerary_ids: tuple[str, ...]
    kind: str  # "leg" (also "leg2", ...) | "trombone" | "dogleg" | "hold"
    n_variants: int
    max_extra_nm: float


@dataclass(frozen=True)
class RouteGraph:
    nodes: tuple[GraphNode, ...]
    edges: tuple[GraphEdge, ...]
    itineraries: tuple[Itinerary, ...]
    delay_elements: tuple[DelayElement, ...] = ()

    @property
    def edge_nm(self) -> float:
        return float(sum(e.length_nm for e in self.edges))

    @property
    def junction_count(self) -> int:
        return sum(1 for n in self.nodes if n.role in ("merge", "diverge"))


# ---------------------------------------------------------------------------
# Small geometry helpers
# ---------------------------------------------------------------------------


def _xy(nd: WaypointNode) -> XY:
    return float(nd.x_nm), float(nd.y_nm)


def _ckey(x: float, y: float) -> tuple[float, float]:
    """Coordinate identity of a fix (1e-4 NM, about 0.2 m)."""
    return round(float(x), 4) + 0.0, round(float(y), 4) + 0.0


def _dist(a: XY, b: XY) -> float:
    return math.hypot(b[0] - a[0], b[1] - a[1])


def _angle_deg(a: float, b: float) -> float:
    return abs(math.degrees(math.remainder(a - b, math.tau)))


def _tail_start(nodes: Sequence[WaypointNode]) -> int:
    """Index of the tangent node: the last fix before the RF chain into JOIN (or JOIN itself)."""
    i = len(nodes) - 2
    while i >= 1 and nodes[i].kind == "RF":
        i -= 1
    return max(i, 0)


def _route_length(nodes: Sequence[WaypointNode]) -> float:
    return float(sum(leg_length_nm(a, b) for a, b in zip(nodes, nodes[1:], strict=False)))


def _rf_sweep_rad(nodes: Sequence[WaypointNode]) -> float:
    return float(
        sum(
            leg_length_nm(a, b) / float(b.radius_nm)
            for a, b in zip(nodes, nodes[1:], strict=False)
            if b.kind == "RF" and b.radius_nm
        )
    )


Sampled = tuple[NDArray[np.float64], NDArray[np.float64], NDArray[np.float64]]


def sample_route(nodes: Sequence[WaypointNode], step_nm: float = 0.5) -> Sampled:
    """``(points (m, 2), along-track NM (m,), heading rad (m,))`` of a node route."""
    pts, _ = _sample_nodes_xy(tuple(nodes), step_nm)
    if len(pts) < 2:
        return pts, np.zeros(len(pts)), np.zeros(len(pts))
    seg = np.diff(pts, axis=0)
    s = np.r_[0.0, np.cumsum(np.hypot(seg[:, 0], seg[:, 1]))]
    d = np.gradient(pts, axis=0)
    return pts, s, np.arctan2(d[:, 1], d[:, 0])


def matched_runs(
    a: Sampled, b: Sampled, cfg: RouteGraphConfig
) -> list[tuple[float, float, float, float]]:
    """Sustained "same segment" runs between two sampled curves (the hysteresis band).

    Returns ``(a_from, a_to, b_from, b_to)`` along-track intervals. A run needs a stretch of at
    least ``match_min_run_nm`` inside the start band, is extended through the keep band, and
    bridges gaps shorter than ``match_break_nm``.
    """
    pa, sa, ha = a
    pb, sb, hb = b
    if len(pa) < 2 or len(pb) < 2:
        return []
    dist = np.hypot(pa[:, None, 0] - pb[None, :, 0], pa[:, None, 1] - pb[None, :, 1])
    dh = np.abs(np.degrees(np.remainder(ha[:, None] - hb[None, :] + np.pi, 2 * np.pi) - np.pi))
    d_keep = np.where(dh <= cfg.match_keep_deg, dist, np.inf)
    j_keep = np.argmin(d_keep, axis=1)
    keep = d_keep[np.arange(len(pa)), j_keep] <= cfg.match_keep_nm
    start = np.where(dh <= cfg.match_start_deg, dist, np.inf).min(axis=1) <= cfg.match_start_nm
    idx = np.flatnonzero(keep)
    if not len(idx):
        return []
    groups: list[tuple[int, int]] = []
    g0 = prev = int(idx[0])
    for k in idx[1:]:
        k = int(k)
        if sa[k] - sa[prev] > cfg.match_break_nm + 1e-9:
            groups.append((g0, prev))
            g0 = k
        prev = k
    groups.append((g0, prev))
    out: list[tuple[float, float, float, float]] = []
    for i0, i1 in groups:
        best = 0.0
        run0: int | None = None
        for k in range(i0, i1 + 1):
            if start[k]:
                run0 = k if run0 is None else run0
                best = max(best, float(sa[k] - sa[run0]))
            else:
                run0 = None
        if best + 1e-9 < cfg.match_min_run_nm:
            continue
        jb = j_keep[i0 : i1 + 1][keep[i0 : i1 + 1]]
        out.append((float(sa[i0]), float(sa[i1]), float(sb[jb.min()]), float(sb[jb.max()])))
    return out


def _spoke_share_nm(p: XY, ta: XY, tb: XY, cfg: RouteGraphConfig) -> float:
    """Shared length of two straight legs leaving ``p`` under the same hysteresis band."""
    la, lb = _dist(p, ta), _dist(p, tb)
    if min(la, lb) < 1e-9:
        return 0.0
    theta = _angle_deg(
        math.atan2(ta[1] - p[1], ta[0] - p[0]), math.atan2(tb[1] - p[1], tb[0] - p[0])
    )
    if theta > cfg.match_start_deg:
        return 0.0
    half = math.sin(math.radians(theta) / 2.0)
    s_keep = math.inf if half < 1e-12 else cfg.match_keep_nm / (2.0 * half)
    return min(s_keep, la, lb)


# ---------------------------------------------------------------------------
# Entry gates and base routes
# ---------------------------------------------------------------------------


def entry_gates(
    xy: NDArray[np.float64], cover_nm: float, max_gates: int = 3
) -> list[tuple[XY, list[int]]]:
    """Cover the entry points of one entry fix with at most ``max_gates`` gates.

    Greedy and order-independent: each gate is centred on the median of the members within
    ``cover_nm`` of the member that covers the most still-uncovered entries. Entries left
    uncovered after ``max_gates`` are attached to their nearest gate (and may then lie beyond
    the sequencer's capture radius, which is reported as unassigned).
    """
    pts = np.asarray(xy, dtype=float).reshape(-1, 2)
    if not len(pts):
        return []
    remaining = list(range(len(pts)))
    gates: list[tuple[XY, list[int]]] = []
    while remaining and len(gates) < max_gates:
        sub = pts[remaining]
        dist = np.hypot(sub[:, None, 0] - sub[None, :, 0], sub[:, None, 1] - sub[None, :, 1])
        cover = dist <= cover_nm
        score = [
            (-int(cover[i].sum()), float(dist[i][cover[i]].sum()), float(sub[i, 0]), float(sub[i, 1]))
            for i in range(len(sub))
        ]
        seed = int(np.lexsort(np.array(score).T[::-1])[0])
        members = [remaining[i] for i in np.flatnonzero(cover[seed])]
        centre = np.median(pts[members], axis=0)
        inside = [m for m in members if float(np.hypot(*(pts[m] - centre))) <= cover_nm]
        gates.append(((float(centre[0]), float(centre[1])), inside or members))
        taken = set(inside or members)
        remaining = [i for i in remaining if i not in taken]
    for i in remaining:
        k = int(np.argmin([_dist(g[0], (float(pts[i, 0]), float(pts[i, 1]))) for g in gates]))
        gates[k][1].append(i)
    return gates


def _spoke(p: XY, rwy: RunwaySpec, s_join: float, radius: float) -> list[WaypointNode]:
    """Shortest tangent straight + RF onto the final from ``p`` (tangent node first)."""
    return tangent_final(p[0], p[1], s_join, radius, runway=rwy)


def _complete_link(
    names: list[str], share: Callable[[str, str], float], min_share: float
) -> list[list[str]]:
    """Agglomerate ``names`` while every pair of a merged group shares >= ``min_share``."""
    groups = [[n] for n in sorted(names)]
    while True:
        best: tuple[float, int, int] | None = None
        for i, j in itertools.combinations(range(len(groups)), 2):
            link = min(share(a, b) for a in groups[i] for b in groups[j])
            if link >= min_share and (best is None or link > best[0] + 1e-9):
                best = (link, i, j)
        if best is None:
            return groups
        _, i, j = best
        groups[i] = sorted(groups[i] + groups[j])
        del groups[j]


def _prefix_tree(
    start: XY,
    weights: dict[str, float],
    rwys: dict[str, RunwaySpec],
    s_join: dict[str, float],
    radius: float,
    cfg: RouteGraphConfig,
) -> dict[str, list[XY]]:
    """Shared trunk fixes between ``start`` and each runway's tangent tail.

    Routes leaving one gate toward different runways share a trunk for as long as they stay
    inside the hysteresis band, then split at a diverge fix placed as far downstream as a
    legal turn (``max_diverge_turn_deg``) and minimum legs allow. Recurses so a three-way
    fan can split in two stages.
    """
    out: dict[str, list[XY]] = {r: [] for r in weights}

    def tangent(p: XY, r: str) -> XY:
        return _xy(_spoke(p, rwys[r], s_join[r], radius)[0])

    def place(p: XY, group: list[str], first: bool) -> XY | None:
        targets = {r: tangent(p, r) for r in group}
        wsum = sum(weights[r] for r in group)
        cx = sum(weights[r] * targets[r][0] for r in group) / wsum
        cy = sum(weights[r] * targets[r][1] for r in group) / wsum
        length = _dist(p, (cx, cy))
        if length < 1e-6:
            return None
        ux, uy = (cx - p[0]) / length, (cy - p[1]) / length
        shared = min(
            _spoke_share_nm(p, targets[a], targets[b], cfg)
            for a, b in itertools.combinations(group, 2)
        )
        d_min = max(cfg.match_min_run_nm, cfg.min_first_leg_nm if first else cfg.min_leg_nm)
        d = min(shared, length - cfg.min_leg_nm)
        trunk_hdg = math.atan2(uy, ux)
        while d >= d_min - 1e-9:
            cand = (p[0] + d * ux, p[1] + d * uy)
            ok = True
            for r in group:
                nxt = tangent(cand, r)
                leg = _dist(cand, nxt)
                turn = _angle_deg(math.atan2(nxt[1] - cand[1], nxt[0] - cand[0]), trunk_hdg)
                if leg < cfg.min_leg_nm or turn > cfg.max_diverge_turn_deg:
                    ok = False
                    break
            if ok:
                return cand
            d -= cfg.sample_step_nm
        return None

    def rec(p: XY, group: list[str], depth: int) -> None:
        if len(group) < 2 or depth >= 3:
            return
        targets = {r: tangent(p, r) for r in group}
        clusters = _complete_link(
            group,
            lambda a, b: _spoke_share_nm(p, targets[a], targets[b], cfg),
            cfg.match_min_run_nm,
        )
        for cl in clusters:
            if len(cl) < 2:
                continue
            d = place(p, cl, first=depth == 0)
            if d is None:
                continue
            for r in cl:
                out[r].append(d)
            rec(d, cl, depth + 1)

    rec(start, sorted(weights), 0)
    return out


def _assemble(
    start: XY, fixes: Sequence[XY], rwy: RunwaySpec, s_join: float, radius: float
) -> list[WaypointNode]:
    last = fixes[-1] if fixes else start
    return [
        WaypointNode(start[0], start[1], "IF"),
        *(WaypointNode(x, y, "TF") for x, y in fixes),
        *_spoke(last, rwy, s_join, radius),
    ]


def _merge_point(
    g: XY, trunk: Sequence[WaypointNode], own_len: float, cfg: RouteGraphConfig
) -> tuple[int, XY] | None:
    """Earliest legal merge of a feeder from ``g`` onto the straight legs of ``trunk``.

    Returns ``(leg index i, point on trunk[i-1] -> trunk[i])``. The intercept must lie within
    ``merge_turn_deg`` (steep enough that the close-parallel stretch stays short, shallow
    enough to fly without a fillet) and the detour over the feeder's own base route must stay
    below ``max_merge_detour_frac``.
    """
    lo, hi = cfg.merge_turn_deg
    t_idx = _tail_start(trunk)
    remaining = [0.0] * len(trunk)
    for i in range(len(trunk) - 2, -1, -1):
        remaining[i] = remaining[i + 1] + leg_length_nm(trunk[i], trunk[i + 1])
    for i in range(1, t_idx + 1):
        a, b = trunk[i - 1], trunk[i]
        if b.kind != "TF":
            continue
        leg = _dist(_xy(a), _xy(b))
        if leg < 1e-6:
            continue
        ux, uy = (b.x_nm - a.x_nm) / leg, (b.y_nm - a.y_nm) / leg
        hdg = math.atan2(uy, ux)
        d_first = cfg.min_first_leg_nm if i == 1 else cfg.min_leg_nm
        n = max(1, int(math.ceil(leg / cfg.sample_step_nm)))
        for k in range(1, n + 1):
            t = leg * k / n
            at_node = k == n
            if at_node and i >= t_idx:
                continue  # never merge at the tangent node itself
            if not at_node and (t < d_first or leg - t < cfg.min_leg_nm):
                continue
            m = (b.x_nm, b.y_nm) if at_node else (a.x_nm + t * ux, a.y_nm + t * uy)
            feed = _dist(g, m)
            if feed < cfg.min_leg_nm:
                continue
            turn = _angle_deg(math.atan2(m[1] - g[1], m[0] - g[0]), hdg)
            if not lo - 1e-9 <= turn <= hi + 1e-9:
                continue
            total = feed + (leg - t) + remaining[i]
            if total > own_len * (1.0 + cfg.max_merge_detour_frac):
                continue
            return i, (float(m[0]), float(m[1]))
    return None


def _insert_on_leg(routes: dict[RouteKey, list[WaypointNode]], a: XY, b: XY, m: XY) -> None:
    """Insert fix ``m`` between consecutive nodes ``a -> b`` in every route that has that leg."""
    ka, kb, km = _ckey(*a), _ckey(*b), _ckey(*m)
    if km in (ka, kb):
        return
    for key, nodes in routes.items():
        for i in range(1, len(nodes)):
            if _ckey(*_xy(nodes[i - 1])) == ka and _ckey(*_xy(nodes[i])) == kb:
                if nodes[i].kind == "TF":
                    routes[key] = [*nodes[:i], WaypointNode(m[0], m[1], "TF"), *nodes[i:]]
                break


def _share_arcs(
    routes: dict[RouteKey, list[WaypointNode]], cfg: RouteGraphConfig
) -> None:
    """Split RF arcs so routes that turn onto one final on the same circle share its fixes."""
    info: dict[RouteKey, tuple[int, int, tuple, float, float]] = {}
    by_circle: dict[tuple, list[RouteKey]] = defaultdict(list)
    for key, nodes in routes.items():
        t = _tail_start(nodes)
        j = len(nodes) - 2
        if j <= t or nodes[j].kind != "RF":
            continue
        rf = nodes[j]
        cx, cy, rad = float(rf.center_x_nm), float(rf.center_y_nm), float(rf.radius_nm)
        circle = (key[1], round(cx, 4), round(cy, 4), round(rad, 4), bool(rf.turn_left))
        side = 1.0 if rf.turn_left else -1.0
        th_t = math.atan2(nodes[t].y_nm - cy, nodes[t].x_nm - cx)
        th_j = math.atan2(rf.y_nm - cy, rf.x_nm - cx)
        sweep = (side * (th_j - th_t)) % math.tau
        info[key] = (t, j, circle, th_t, sweep)
        by_circle[circle].append(key)
    min_part = cfg.min_leg_nm
    for circle, keys in by_circle.items():
        _, cx, cy, rad, left = circle
        side = 1.0 if left else -1.0
        for key in keys:
            t, j, _, th_t, sweep = info[key]
            nodes = routes[key]
            cands = sorted(
                {
                    round(p, 9)
                    for other in keys
                    if other != key
                    for p in [(side * (info[other][3] - th_t)) % math.tau]
                    if 1e-6 < p < sweep - 1e-6
                }
            )
            chosen: tuple[float, ...] = ()
            for size in range(len(cands), 0, -1):
                ok = [
                    c
                    for c in itertools.combinations(cands, size)
                    if all(
                        (q - p) * rad >= min_part - 1e-9
                        for p, q in zip((0.0, *c), (*c, sweep), strict=True)
                    )
                ]
                if ok:
                    chosen = ok[0]
                    break
            cuts: list[float] = []
            for p, q in zip((0.0, *chosen), (*chosen, sweep), strict=True):
                parts = max(1, math.ceil((q - p) / MAX_RF_SWEEP_RAD - 1e-9))
                cuts.extend(p + (q - p) * k / parts for k in range(1, parts + 1))
            arc: list[WaypointNode] = []
            for c in cuts:
                last = abs(c - sweep) < 1e-9
                th = th_t + side * c
                # Reuse the other route's tangent fix exactly when the cut is one of them.
                x, y = (nodes[j].x_nm, nodes[j].y_nm) if last else (
                    cx + rad * math.cos(th), cy + rad * math.sin(th)
                )
                for other in keys:
                    if other != key and not last:
                        p_other = (side * (info[other][3] - th_t)) % math.tau
                        if abs(p_other - c) < 1e-9:
                            ot = routes[other][info[other][0]]
                            x, y = ot.x_nm, ot.y_nm
                arc.append(WaypointNode(x, y, "RF", cx, cy, rad, left))
            routes[key] = [*nodes[: t + 1], *arc, *nodes[j + 1 :]]


# ---------------------------------------------------------------------------
# Delay elements (charted, flown through StretchVariant levers)
# ---------------------------------------------------------------------------


def _in_grid(nodes: Sequence[WaypointNode], env: TmaEnvironment, margin_nm: float = 1.0) -> bool:
    g = getattr(env, "grid", None)
    if g is None:
        return True
    x1 = g.x0 + g.nx * g.cell_nm
    y1 = g.y0 + g.ny * g.cell_nm
    return all(
        g.x0 + margin_nm <= n.x_nm <= x1 - margin_nm and g.y0 + margin_nm <= n.y_nm <= y1 - margin_nm
        for n in nodes
    )


def _bisect_extra(fn: Callable[[float], float | None], hi: float, target: float) -> float:
    """Largest parameter in ``[0, hi]`` whose extra length ``fn`` does not exceed ``target``."""
    top = fn(hi)
    if top is not None and top <= target:
        return hi
    lo = 0.0
    for _ in range(24):
        mid = 0.5 * (lo + hi)
        val = fn(mid)
        if val is None or val > target:
            hi = mid
        else:
            lo = mid
    return lo


def trombone_variants(
    base: Sequence[WaypointNode],
    rwy: RunwaySpec,
    s_join: float,
    radius: float,
    target_extra_nm: float,
    cfg: RouteGraphConfig,
    env: TmaEnvironment,
    ident: str,
) -> list[StretchVariant]:
    """Join the final progressively further out along the extended centreline."""
    t = _tail_start(base)
    head = list(base[: t])  # fixes upstream of the tangent node
    if not head:
        return []
    base_len = _route_length(base)
    anchor = _xy(head[-1])

    def build(ext: float) -> list[WaypointNode] | None:
        try:
            nodes = [*head, *_spoke(anchor, rwy, s_join + ext, radius)]
        except ValueError:
            return None
        if len(head) >= 2:
            turn = _angle_deg(
                math.atan2(head[-1].y_nm - head[-2].y_nm, head[-1].x_nm - head[-2].x_nm),
                math.atan2(nodes[len(head)].y_nm - anchor[1], nodes[len(head)].x_nm - anchor[0]),
            )
            if turn > cfg.merge_turn_deg[1]:
                return None
        if _dist(anchor, _xy(nodes[len(head)])) < cfg.min_leg_nm or not _in_grid(nodes, env):
            return None
        return nodes

    def extra(ext: float) -> float | None:
        nodes = build(ext)
        return None if nodes is None else _route_length(nodes) - base_len

    ext_max = _bisect_extra(extra, cfg.trombone_max_ext_nm, target_extra_nm)
    out: list[StretchVariant] = []
    for k in range(1, cfg.stretch_steps + 1):
        frac = k / cfg.stretch_steps
        nodes = build(ext_max * frac)
        if nodes is None:
            continue
        add = _route_length(nodes) - base_len
        if add < 0.5:
            continue
        out.append(StretchVariant(f"{ident}:T{k}", "trombone", frac, tuple(nodes), add))
    return out


def dogleg_variants(
    base: Sequence[WaypointNode],
    rwy: RunwaySpec,
    s_join: float,
    radius: float,
    target_extra_nm: float,
    side: float,
    cfg: RouteGraphConfig,
    env: TmaEnvironment,
    ident: str,
    d_max: float | None = None,
) -> list[StretchVariant]:
    """One offset fix on the longest straight leg, at growing offsets on one side.

    ``d_max`` fixes the largest offset (see ``dogleg_offset_nm``) so that every runway of one
    trunk publishes the same offset fixes instead of its own copy.
    """
    t = _tail_start(base)
    legs = [
        (leg_length_nm(base[i - 1], base[i]), i)
        for i in range(1, t + 1)
        if base[i].kind == "TF"
    ]
    if not legs:
        return []
    length, i = max(legs)
    if length < cfg.dogleg_min_leg_nm:
        return []
    a, b = base[i - 1], base[i]
    ux, uy = (b.x_nm - a.x_nm) / length, (b.y_nm - a.y_nm) / length
    mx, my = 0.5 * (a.x_nm + b.x_nm), 0.5 * (a.y_nm + b.y_nm)
    nx, ny = -uy * side, ux * side
    base_len = _route_length(base)
    start = base[0]
    before = [WaypointNode(n.x_nm, n.y_nm, ident=f"K{k}") for k, n in enumerate(base[1:i], 1)]
    after = [
        WaypointNode(n.x_nm, n.y_nm, ident=f"L{k}") for k, n in enumerate(base[i:t], 1)
    ]  # excludes the tangent node: the tail is recomputed from the last corner

    def build(d: float) -> list[WaypointNode] | None:
        corner = WaypointNode(mx + d * nx, my + d * ny, ident="S")
        try:
            nodes = filleted_approach(start, [*before, corner, *after], s_join, radius, runway=rwy)
        except ValueError:
            return None
        return nodes if _in_grid(nodes, env) else None

    def extra(d: float) -> float | None:
        nodes = build(d)
        return None if nodes is None else _route_length(nodes) - base_len

    if d_max is None:
        d_cap = 0.5 * length * math.tan(math.radians(cfg.dogleg_max_turn_deg))
        d_max = _bisect_extra(extra, d_cap, target_extra_nm)
    out: list[StretchVariant] = []
    for k in range(1, cfg.stretch_steps + 1):
        frac = k / cfg.stretch_steps
        nodes = build(d_max * frac)
        if nodes is None:
            continue
        add = _route_length(nodes) - base_len
        if add < 0.5:
            continue
        out.append(StretchVariant(f"{ident}:D{k}", "dogleg", frac, tuple(nodes), add))
    return out


def dogleg_offset_nm(
    base: Sequence[WaypointNode],
    rwy: RunwaySpec,
    s_join: float,
    radius: float,
    target_extra_nm: float,
    side: float,
    cfg: RouteGraphConfig,
    env: TmaEnvironment,
) -> float | None:
    """Largest dogleg offset on ``base`` that adds at most ``target_extra_nm`` of track."""
    probe = dogleg_variants(
        base, rwy, s_join, radius, target_extra_nm, side,
        dataclasses.replace(cfg, stretch_steps=1), env, "probe",
    )
    if not probe:
        return None
    corner = next(n for n in probe[0].nodes if n.ident == "S")
    t = _tail_start(base)
    length, i = max(
        (leg_length_nm(base[k - 1], base[k]), k) for k in range(1, t + 1) if base[k].kind == "TF"
    )
    a, b = base[i - 1], base[i]
    return _dist((0.5 * (a.x_nm + b.x_nm), 0.5 * (a.y_nm + b.y_nm)), _xy(corner))


def delay_apex(track_xy: NDArray[np.float64], direct: Sampled) -> tuple[XY, float, float]:
    """Where a flown track is farthest from its direct route.

    Returns ``(apex point, its distance from the direct route NM, extra track NM)``.
    """
    xy = np.asarray(track_xy, dtype=float).reshape(-1, 2)
    pts, s, _ = direct
    if len(xy) < 2 or len(pts) < 2:
        return (math.nan, math.nan), 0.0, 0.0
    d = np.hypot(xy[:, None, 0] - pts[None, :, 0], xy[:, None, 1] - pts[None, :, 1]).min(axis=1)
    k = int(d.argmax())
    flown = float(np.hypot(np.diff(xy[:, 0]), np.diff(xy[:, 1])).sum())
    return (float(xy[k, 0]), float(xy[k, 1])), float(d[k]), flown - float(s[-1])


def stretch_leg_clusters(
    origin: XY, apexes: Sequence[tuple[XY, float]], cfg: RouteGraphConfig
) -> list[tuple[float, float, float]]:
    """Group delay apexes by their bearing from ``origin``.

    ``apexes`` are ``(point, weight)``; the weight is the track the flight absorbed. Greedy and
    order-independent: the bearing that gathers the most weight within ``stretch_leg_tol_deg``
    becomes a cluster, its members are removed, and the search repeats. The first cluster
    needs ``stretch_leg_lead_share`` of the total weight (scattered evidence charts no leg), a
    further one ``stretch_leg_min_share``. Returns up to
    ``stretch_legs_per_entry`` clusters as ``(bearing rad, reach NM, share of weight)``, where
    the reach is the weighted median distance of the members from ``origin``.
    """
    items = sorted(
        (math.atan2(p[1] - origin[1], p[0] - origin[0]), _dist(origin, p), float(w))
        for p, w in apexes
        if w > 0.0 and _dist(origin, p) > 1e-6
    )
    total = sum(w for _, _, w in items)
    tol = math.radians(cfg.stretch_leg_tol_deg)
    out: list[tuple[float, float, float]] = []
    while items and len(out) < max(0, cfg.stretch_legs_per_entry):
        best: tuple[float, float] | None = None
        for b, _, _ in items:
            got = sum(w for c, _, w in items if abs(math.remainder(c - b, math.tau)) <= tol + 1e-12)
            if best is None or got > best[0] + 1e-9:
                best = (got, b)
        assert best is not None
        need = cfg.stretch_leg_min_share if out else cfg.stretch_leg_lead_share
        if best[0] < need * total:
            break
        mem = [it for it in items if abs(math.remainder(it[0] - best[1], math.tau)) <= tol + 1e-12]
        items = [it for it in items if it not in mem]
        wsum = sum(w for _, _, w in mem)
        bearing = math.atan2(
            sum(w * math.sin(b) for b, _, w in mem), sum(w * math.cos(b) for b, _, w in mem)
        )
        acc, reach = 0.0, mem[-1][1]
        for _, r, w in sorted(mem, key=lambda it: it[1]):
            acc += w
            if acc >= 0.5 * wsum - 1e-12:
                reach = r
                break
        out.append((bearing, reach, wsum / total))
    return out


@dataclass(frozen=True)
class StretchLegPlan:
    """One stretch leg of one entry gate: a charted line and the points where it is left.

    ``lead_in`` are fixes between the gate and the line (a secondary gate merging onto the
    leg of its entry fix). ``corners`` are the turn-in points along the line, nearest first.
    ``after[i]`` maps a runway to the fixes it shares with the other runways between
    ``corners[i]`` and its own turn onto the final.
    """

    kind: str
    lead_in: tuple[XY, ...]
    corners: tuple[XY, ...]
    after: tuple[dict[str, tuple[XY, ...]], ...] = ()


def _stretch_leg_route(
    start: XY, fixes: Sequence[XY], turn_at: int, rwy: RunwaySpec, s_join: float, radius: float,
    cfg: RouteGraphConfig, env: TmaEnvironment, depart_hdg: float | None = None,
) -> list[WaypointNode] | None:
    """``start`` through ``fixes`` (the turn-in corner is ``fixes[turn_at]``) onto the final.

    ``depart_hdg`` is the base course at ``start``; see ``stretch_leg_max_first_turn_deg``.
    """
    wps = [
        WaypointNode(x, y, ident="S" if i == turn_at else f"K{i}") for i, (x, y) in enumerate(fixes)
    ]
    first = math.atan2(fixes[0][1] - start[1], fixes[0][0] - start[0])
    turn_out = (
        depart_hdg is not None
        and _angle_deg(first, depart_hdg) > cfg.stretch_leg_max_first_turn_deg
    )
    try:
        nodes = filleted_approach(
            WaypointNode(start[0], start[1], "IF"), wps, s_join, radius,
            initial_heading=depart_hdg if turn_out else None, runway=rwy,
        )
    except ValueError:
        return None
    if len(nodes) < 3:
        return None
    if not turn_out and leg_length_nm(nodes[0], nodes[1]) < cfg.min_first_leg_nm:
        return None
    return nodes if _in_grid(nodes, env) else None


def stretch_leg_stations(
    origin: XY,
    aim: XY,
    base_len: float,
    rwy: RunwaySpec,
    s_join: float,
    radius: float,
    target_extra_nm: float,
    cfg: RouteGraphConfig,
    env: TmaEnvironment,
    depart_hdg: float | None = None,
) -> list[XY]:
    """Turn-in points along the leg ``origin -> aim`` that add equal steps of track.

    The leg runs past ``aim`` if the target needs it and the airspace allows. The steps are
    ``target_extra_nm / stretch_steps`` apart; a step the geometry cannot reach is left out.
    """
    span = _dist(origin, aim)
    if span < 1e-6:
        return []
    ux, uy = (aim[0] - origin[0]) / span, (aim[1] - origin[1]) / span
    step = cfg.sample_step_nm
    cands: list[tuple[float, float]] = []
    n = int(math.ceil(2.0 * (span + target_extra_nm) / step))
    for i in range(int(math.ceil(cfg.min_first_leg_nm / step)), n + 1):
        t = i * step
        nodes = _stretch_leg_route(
            origin, [(origin[0] + t * ux, origin[1] + t * uy)], 0, rwy, s_join, radius, cfg, env,
            depart_hdg,
        )
        if nodes is not None:
            cands.append((_route_length(nodes) - base_len, t))
    out: list[float] = []
    for k in range(1, cfg.stretch_steps + 1):
        want = target_extra_nm * k / cfg.stretch_steps
        near = [(abs(e - want), t) for e, t in cands if e >= 0.5 and abs(e - want) <= step]
        if near and min(near)[1] not in out:
            out.append(min(near)[1])
    return [(origin[0] + t * ux, origin[1] + t * uy) for t in sorted(out)]


def stretch_leg_merge(g: XY, origin: XY, aim: XY, cfg: RouteGraphConfig) -> XY | None:
    """Earliest point of the leg ``origin -> aim`` a feeder from ``g`` can legally merge onto."""
    span = _dist(origin, aim)
    if span < 1e-6:
        return None
    ux, uy = (aim[0] - origin[0]) / span, (aim[1] - origin[1]) / span
    hdg = math.atan2(uy, ux)
    lo, hi = cfg.merge_turn_deg
    step = cfg.sample_step_nm
    for i in range(int(math.ceil(cfg.min_first_leg_nm / step)), int(math.ceil(2.0 * span / step)) + 1):
        m = (origin[0] + i * step * ux, origin[1] + i * step * uy)
        if _dist(g, m) < cfg.min_first_leg_nm:
            continue
        turn = _angle_deg(math.atan2(m[1] - g[1], m[0] - g[0]), hdg)
        if lo - 1e-9 <= turn <= hi + 1e-9:
            return m
    return None


def stretch_leg_variants(
    base: Sequence[WaypointNode],
    plan: StretchLegPlan,
    rwy: RunwaySpec,
    s_join: float,
    radius: float,
    cfg: RouteGraphConfig,
    env: TmaEnvironment,
    ident: str,
    accept: Callable[[list[WaypointNode]], Sequence[WaypointNode] | None] | None = None,
) -> list[StretchVariant]:
    """The itinerary's ways to fly ``plan``: one per turn-in point.

    Every variant flies the same charted leg and differs only by where it turns in, so the
    element is one line with a few turn-in points (a downwind with its base turns). After
    the turn-in a variant follows the fixes its runways share (``plan.after``); if that is
    not buildable, or ``accept`` rejects it, it turns straight onto its own final. ``accept``
    may also return the nodes to publish (altitude windows added).
    """
    start = _xy(base[0])
    base_len = _route_length(base)
    depart = math.atan2(base[1].y_nm - base[0].y_nm, base[1].x_nm - base[0].x_nm)
    tag = "L" if plan.kind == "leg" else f"L{plan.kind[3:]}_"
    out: list[StretchVariant] = []
    for k, corner in enumerate(plan.corners, 1):
        shared = plan.after[k - 1].get(rwy.ident, ()) if plan.after else ()
        for tail in dict.fromkeys((tuple(shared), ())):
            nodes = _stretch_leg_route(
                start, [*plan.lead_in, corner, *tail], len(plan.lead_in), rwy, s_join, radius,
                cfg, env, depart,
            )
            if nodes is None or _route_length(nodes) - base_len < 0.5:
                continue
            done = nodes if accept is None else accept(nodes)
            if done is None:
                continue
            out.append(
                StretchVariant(
                    f"{ident}:{tag}{k}", plan.kind, k / len(plan.corners), tuple(done),
                    _route_length(done) - base_len,
                )
            )
            break
    return out


def runway_tiers(env: TmaEnvironment) -> dict[str, int]:
    """Turn-on altitude tier per runway: 0 = low, 1 = high.

    Parallel runways alternate by lateral position (the high and low side of simultaneous
    approaches). A single runway, or runways that are not parallel, all stay low.
    """
    rws = list(getattr(env, "runways", ()))
    out = {r.ident: 0 for r in rws}
    if len(rws) < 2:
        return out
    ref = rws[0]
    if any(abs(math.remainder(r.course_rad - ref.course_rad, math.tau)) > math.radians(3.0) for r in rws):
        return out
    lateral = sorted((ref.to_local(r.faf_x_nm, r.faf_y_nm)[1], r.ident) for r in rws)
    for i, (_, ident) in enumerate(lateral):
        out[ident] = i % 2
    return out


def apply_turn_on_tier(
    nodes: Sequence[WaypointNode],
    tier: int,
    vertical_sep_ft: float,
    cfg: RouteGraphConfig,
    *,
    through_join: bool = True,
) -> list[WaypointNode]:
    """Altitude windows on the runway-locked tail (tangent node to JOIN) for one tier.

    The low tier gets a ceiling that rises with track distance before JOIN; the high tier a
    floor one separation minimum (plus margin) above that ceiling. Both are capped so that the
    high floor never exceeds ``tier_max_floor_ft``. ``through_join=False`` leaves JOIN free
    (the weaker window, for routes too short to lose the tier's height on the final).
    """
    out = list(nodes)
    if len(out) < 3:
        return out
    to_faf = [0.0] * len(out)
    for i in range(len(out) - 2, -1, -1):
        to_faf[i] = to_faf[i + 1] + leg_length_nm(out[i], out[i + 1])
    gap = float(vertical_sep_ft) + cfg.tier_margin_ft
    for i in range(max(_tail_start(out), 1), len(out) - (1 if through_join else 2)):
        ceiling = cfg.tier_join_ceiling_ft + cfg.tier_slope_ft_per_nm * (to_faf[i] - to_faf[-2])
        ceiling = min(ceiling, cfg.tier_max_floor_ft - gap)
        if tier:
            out[i] = dataclasses.replace(out[i], alt_min_ft=ceiling + gap, alt_max_ft=None)
        else:
            out[i] = dataclasses.replace(out[i], alt_min_ft=None, alt_max_ft=ceiling)
    return out


def hold_variants(
    base: Sequence[WaypointNode],
    radius: float,
    cfg: RouteGraphConfig,
    env: TmaEnvironment,
    ident: str,
) -> list[StretchVariant]:
    """Bounded racetrack at a metering fix on the first straight leg (overflow delay).

    The racetrack leaves the leg at the metering fix, turns 180 deg on the side away from the
    airport, flies an outbound leg, turns back and rejoins the same leg at the same fix.
    """
    if len(base) < 3 or base[1].kind != "TF":
        return []
    a, b = base[0], base[1]
    leg = _dist(_xy(a), _xy(b))
    need = cfg.hold_outbound_nm + 2.0 * cfg.min_leg_nm + cfg.min_first_leg_nm
    if leg < need:
        return []
    ux, uy = (b.x_nm - a.x_nm) / leg, (b.y_nm - a.y_nm) / leg
    # Metering fix far enough in that offset entries have converged onto the leg.
    t = max(cfg.min_first_leg_nm + cfg.hold_outbound_nm, 0.45 * leg)
    t = min(t, leg - cfg.min_leg_nm)
    hx, hy = a.x_nm + t * ux, a.y_nm + t * uy
    side = 1.0 if (-uy * hx + ux * hy) >= 0.0 else -1.0  # turn away from the FAF origin
    nx, ny = -uy * side, ux * side
    left = side > 0.0

    def arc(cx: float, cy: float, a0: float, tag: str) -> list[WaypointNode]:
        out = []
        for k in (1, 2):
            th = a0 + side * k * math.pi / 2.0
            out.append(
                WaypointNode(cx + radius * math.cos(th), cy + radius * math.sin(th),
                             "RF", cx, cy, radius, left, f"{tag}{k}")
            )
        return out

    c1 = (hx + radius * nx, hy + radius * ny)
    a1 = math.atan2(hy - c1[1], hx - c1[0])
    lo = cfg.hold_outbound_nm
    c2 = (c1[0] - lo * ux, c1[1] - lo * uy)
    loop = [
        *arc(c1[0], c1[1], a1, "HA"),
        WaypointNode(hx + 2 * radius * nx - lo * ux, hy + 2 * radius * ny - lo * uy, ident="HO"),
        *arc(c2[0], c2[1], a1 + math.pi, "HB"),
        WaypointNode(hx, hy, ident="HR"),
    ]
    circuit = 2.0 * math.pi * radius + 2.0 * lo
    out: list[StretchVariant] = []
    for n in cfg.hold_circuits:
        nodes = [a, WaypointNode(hx, hy, ident="HF")]
        for _ in range(int(n)):
            nodes.extend(loop)
        nodes.extend(base[1:])
        if not _in_grid(nodes, env):
            continue
        out.append(StretchVariant(f"{ident}:H{int(n)}", "hold", float(n), tuple(nodes), n * circuit))
    return out


# ---------------------------------------------------------------------------
# Extraction
# ---------------------------------------------------------------------------


@dataclass
class _Stream:
    entry_fix: str
    runway: str
    gate: str
    gate_xy: XY
    flight: ArrivalFlight  # representative entry state at the gate
    members: list[tuple[str, str]]  # (wave_id, flight_id)
    delays: list[float]
    dogleg_sides: list[float]


def _probe(
    sim: Any, flight: ArrivalFlight, nodes: Sequence[WaypointNode], wind: WindSpec, env: TmaEnvironment
) -> tuple[int, Trajectory4D | None]:
    """How many probe speeds fly ``nodes`` cleanly, and one such rollout."""
    rwy = env_runway_spec(env, flight.runway)
    specs = [(flight, tuple(nodes), cas, wind, 0, False) for cas in PROBE_CAS_KT]
    good: list[Trajectory4D] = []
    for tr in sim.simulate_nodes_batch(specs):
        if not (tr.strangetide_feasible and tr.reached_gate):
            continue
        if check_faf_gate(tr, rwy.faf_gate, runway=rwy) or check_keep_outs(tr, env.keep_outs):
            continue
        good.append(tr)
    return len(good), (good[0] if good else None)


def _name_nodes(
    routes: dict[RouteKey, list[WaypointNode]], gate_names: dict[tuple[float, float], str]
) -> tuple[dict[RouteKey, list[WaypointNode]], dict[tuple[float, float], tuple[str, str]]]:
    """Give every distinct fix one ident and a role from how the routes use it."""
    succ: dict[tuple, set[tuple]] = defaultdict(set)
    pred: dict[tuple, set[tuple]] = defaultdict(set)
    role: dict[tuple, str] = {}
    for (_, rwy), nodes in routes.items():
        keys = [_ckey(*_xy(n)) for n in nodes]
        for a, b in zip(keys, keys[1:], strict=False):
            succ[a].add(b)
            pred[b].add(a)
        t = _tail_start(nodes)
        tag = rwy or "RWY"
        for i, k in enumerate(keys):
            if i == 0:
                role[k] = "entry"
            elif i == len(keys) - 1:
                role[k] = f"faf:{tag}"
            elif i == len(keys) - 2:
                role[k] = f"join:{tag}"
            elif i > t:
                role.setdefault(k, "arc")
            elif i == t:
                role.setdefault(k, "tangent")
            else:
                role.setdefault(k, "fix")
    for k in list(role):
        if role[k] in ("fix", "tangent", "arc"):
            if len(pred[k]) > 1:
                role[k] = "merge"
            elif len(succ[k]) > 1:
                role[k] = "diverge"
    prefix = {"merge": "M", "diverge": "D", "tangent": "T", "arc": "A", "fix": "W"}
    counters: Counter[str] = Counter()
    names: dict[tuple, tuple[str, str]] = {}
    for k in sorted(role):
        r = role[k]
        if r == "entry":
            names[k] = (gate_names.get(k, f"E{len(names)}"), "entry")
        elif r.startswith(("faf:", "join:")):
            kind, tag = r.split(":")
            base = kind.upper()
            names[k] = (base if tag == "RWY" else f"{tag}_{base}", kind)
        else:
            counters[r] += 1
            names[k] = (f"{prefix[r]}{counters[r]}", r)
    named = {
        key: [dataclasses.replace(n, ident=names[_ckey(*_xy(n))][0]) for n in nodes]
        for key, nodes in routes.items()
    }
    return named, names


def extract_route_graph(
    phase1: Phase1Result,
    env: TmaEnvironment,
    sim: StrangetideSimulator,
    *,
    name: str = "phase2_route_graph",
    config: RouteGraphConfig | None = None,
    seq_config: ChartSequencerConfig | None = None,
    required_pairs: Sequence[tuple[str, str]] | None = None,
) -> ProcedureChart:
    """Build a route-graph chart from converged Phase 1 solutions (see module docstring).

    ``required_pairs`` are the ``(entry_fix, runway)`` route obligations; by default every
    observed entry fix to every runway of ``env`` (``config.cover_all_pairs``) or only the
    observed pairs. Returns a ``ProcedureChart`` whose ``graph`` is the ``RouteGraph`` and
    whose branches are its compiled itineraries. Unflyable obligations, entries no gate can
    capture and replay decisions are reported in ``validation`` / ``unassigned`` /
    ``pruning_log``, never hidden.
    """
    from mountaincarve.chart.sequencer import ChartSequencerConfig, solve_wave_on_chart

    cfg = config or RouteGraphConfig()
    seq = seq_config or ChartSequencerConfig(beam_width=2, cps=2)
    multi = env_is_multi_runway(env)
    waves_by_id = {w.wave_id: w for w in phase1.waves}
    feasible = [wid for wid in phase1.feasible_wave_ids if wid in waves_by_id]
    notes: list[str] = []

    # --- evidence: entries, delays and dogleg sides per (entry fix, runway) ----------------
    tg = TransitionGraph()
    by_entry: dict[str, list[tuple[str, ArrivalFlight, float, float]]] = defaultdict(list)
    tracks: dict[tuple[str, str], NDArray[np.float64]] = {}
    wind = phase1.waves[0].wind if phase1.waves else WindSpec()
    for wid in feasible:
        wave = waves_by_id[wid]
        sol = phase1.solutions[wid]
        noms = sim.get_wave_nominals(wave)
        chains = getattr(sol, "chains", {}) or {}
        for f in wave.flights:
            tr = sol.trajectories[f.flight_id]
            tg.add_trajectory(tr.xyz, env.grid)
            tracks[(wid, f.flight_id)] = np.asarray(tr.xyz, dtype=float)[:, :2]
            delay = max(0.0, tr.faf_time_s - noms[f.flight_id].t_nom_s)
            side = 0.0
            ch = chains.get(f.flight_id)
            offs = [p.d_nm for p in getattr(ch, "structural", ()) if isinstance(p, Dogleg)]
            if offs:
                side = math.copysign(1.0, max(offs, key=abs))
            by_entry[f.entry_fix].append((wid, f, delay, side))
    if not by_entry:
        return ProcedureChart(name=name, branches=(), transition_graph=tg,
                              validation=("no feasible Phase 1 wave: nothing to chart",))

    rwy_ids = [r.ident for r in getattr(env, "runways", ())] if multi else [""]
    rwys = {r: env_runway_spec(env, r) for r in rwy_ids}
    observed_pairs = {(e, f.runway if multi else "") for e, items in by_entry.items() for _, f, _, _ in items}
    if required_pairs is not None:
        pairs = sorted({(e, r if multi else "") for e, r in required_pairs} | observed_pairs)
    elif cfg.cover_all_pairs:
        pairs = sorted({(e, r) for e in by_entry for r in rwy_ids} | observed_pairs)
    else:
        pairs = sorted(observed_pairs)
    for e, r in pairs:
        if e not in by_entry:
            notes.append(f"coverage: {env_stream_key(env, e, r)}: entry fix never observed; no route")
    pairs = [(e, r) for e, r in pairs if e in by_entry and r in rwys]

    # --- entry gates -------------------------------------------------------------------------
    cover_nm = cfg.gate_cover_frac * float(seq.entry_capture_nm)
    streams: dict[RouteKey, _Stream] = {}
    gate_xy: dict[str, XY] = {}
    gate_entry: dict[str, str] = {}
    unassigned: list[UnassignedFlight] = []
    for entry in sorted(by_entry):
        items = by_entry[entry]
        pts = np.array([(f.entry_x_nm, f.entry_y_nm) for _, f, _, _ in items], dtype=float)
        gates = entry_gates(pts, cover_nm, cfg.max_gates_per_entry)
        gates.sort(key=lambda g: (-len(g[1]), g[0]))
        for gi, (centre, members) in enumerate(gates):
            gid = entry if gi == 0 else f"{entry}{gi + 1}"
            gate_xy[gid] = centre
            gate_entry[gid] = entry
            fl = [items[m][1] for m in members]
            alt = float(np.median([f.entry_alt_ft for f in fl]))
            cas = float(np.median([f.entry_cas_kt for f in fl]))
            for e, r in pairs:
                if e != entry:
                    continue
                mem = [items[m] for m in members if (items[m][1].runway if multi else "") == r]
                rep = ArrivalFlight(
                    flight_id=f"REP_{gid}_{r or 'RWY'}", entry_fix=entry, entry_time_s=0.0,
                    entry_x_nm=centre[0], entry_y_nm=centre[1], entry_alt_ft=alt,
                    entry_cas_kt=cas, runway=r,
                )
                streams[(gid, r)] = _Stream(
                    entry, r, gid, centre, rep,
                    [(wid, f.flight_id) for wid, f, _, _ in mem],
                    [d for _, _, d, _ in mem],
                    [s for _, _, _, s in mem if s],
                )
            for m in members:
                wid, f, _, _ = items[m]
                if _dist(centre, (f.entry_x_nm, f.entry_y_nm)) > float(seq.entry_capture_nm):
                    unassigned.append(UnassignedFlight(wid, f.flight_id, entry, f.runway if multi else ""))
    if unassigned:
        notes.append(
            f"coverage: {len(unassigned)} training flight(s) enter beyond the capture radius of "
            f"every gate (max {cfg.max_gates_per_entry} gates per entry fix)"
        )

    # --- base routes: per-runway join station, then prefix sharing per gate -------------------
    radius = cfg.radius_factor * min_turn_radius_nm(cfg.max_cas_kt, cfg.rf_alt_ft)
    s_join: dict[str, float] = {}
    for r in rwy_ids:
        base_s = max(PROTO_MIN_FINAL_NM, float(rwys[r].faf_gate.min_stabilized_nm))
        obs = [st for st in streams.values() if st.runway == r and st.members]
        pick = base_s + cfg.join_ladder_nm[-1]
        for ext in cfg.join_ladder_nm:
            if all(
                _probe(sim, st.flight, _assemble(st.gate_xy, (), rwys[r], base_s + ext, radius), wind, env)[0]
                for st in obs
            ):
                pick = base_s + ext
                break
        else:
            if obs:
                notes.append(f"base_route: runway {r or 'default'}: no join station in the ladder "
                             f"flies every observed stream; using {pick:.1f} NM")
        s_join[r] = pick

    routes: dict[RouteKey, list[WaypointNode]] = {}
    for gid in sorted(gate_xy):
        targets = sorted(r for (g, r) in streams if g == gid)
        weights = {r: len(streams[(gid, r)].members) + 0.25 for r in targets}
        fixes = _prefix_tree(gate_xy[gid], weights, rwys, s_join, radius, cfg)
        for r in targets:
            routes[(gid, r)] = _assemble(gate_xy[gid], fixes[r], rwys[r], s_join[r], radius)

    # --- suffix sharing: converging routes to one runway join at a merge fix ------------------
    def weight(key: RouteKey) -> tuple[float, str, str]:
        return (-float(len(streams[key].members)), key[0], key[1])

    def straight(nodes: Sequence[WaypointNode]) -> Sampled:
        return sample_route(nodes[: _tail_start(nodes) + 1], cfg.sample_step_nm)

    merged: set[RouteKey] = set()
    for r in rwy_ids:
        order = sorted((k for k in routes if k[1] == r), key=weight)
        for bi in range(1, len(order)):
            b = order[bi]
            for a in order[:bi]:
                if a in merged:
                    continue
                same_entry = gate_entry[a[0]] == gate_entry[b[0]]
                if not same_entry and not matched_runs(straight(routes[b]), straight(routes[a]), cfg):
                    continue
                own = _route_length(routes[b])
                found = _merge_point(gate_xy[b[0]], routes[a], own, cfg)
                if found is None:
                    continue
                i, m = found
                trunk = routes[a]
                _insert_on_leg(routes, _xy(trunk[i - 1]), _xy(trunk[i]), m)
                trunk = routes[a]
                at = next(k for k, n in enumerate(trunk) if _ckey(*_xy(n)) == _ckey(*m))
                g = gate_xy[b[0]]
                routes[b] = [WaypointNode(g[0], g[1], "IF"), *trunk[at:]]
                merged.add(b)
                break

    _share_arcs(routes, cfg)

    # --- turn-on tiers, flyability and altitudes -----------------------------------------------
    # Each route takes the strongest window its extremal entries can still fly: tangent fix
    # through JOIN (level 0), upstream of JOIN only (level 1), or none (level 2).
    tiers = runway_tiers(env) if cfg.turn_on_tiers and multi else {}
    two_tiers = len(set(tiers.values())) > 1
    vsep = float(getattr(env, "vertical_sep_ft", 1000.0))
    tier_level: dict[RouteKey, int] = {}

    def tier_of(nodes: Sequence[WaypointNode], key: RouteKey, level: int | None = None) -> list[WaypointNode]:
        level = tier_level.get(key, 2) if level is None else level
        if not two_tiers or level >= 2:
            return list(nodes)
        return apply_turn_on_tier(nodes, tiers.get(key[1], 0), vsep, cfg, through_join=level == 0)

    def extremal(nodes: Sequence[WaypointNode], key: RouteKey) -> Any:
        probe = ChartBranch("tier_probe", streams[key].entry_fix, tuple(nodes), runway=key[1])
        return _branch_probe_metrics(probe, env, sim, wind=wind)

    if two_tiers:
        for key in sorted(routes):
            plain = routes[key]
            ref = extremal(plain, key)
            tier_level[key] = 2
            for level in (0, 1):
                cand = tier_of(plain, key, level)
                if _probe(sim, streams[key].flight, cand, wind, env)[0] and _branch_probe_ok(
                    ref, extremal(cand, key)
                ):
                    tier_level[key] = level
                    routes[key] = cand
                    break
            if tier_level[key]:
                what = "window upstream of JOIN only" if tier_level[key] == 1 else "no altitude window"
                notes.append(
                    f"turn_on_tier: {env_stream_key(env, streams[key].entry_fix, key[1])} via gate "
                    f"{key[0]}: extremal entries cannot fly the full "
                    f"{'high' if tiers.get(key[1]) else 'low'} tier; {what}"
                )

    alts: dict[RouteKey, tuple[float, ...]] = {}
    for key in sorted(routes):
        st = streams[key]
        n_ok, tr = _probe(sim, st.flight, routes[key], wind, env)
        if tr is None:
            plain = tier_of(_assemble(st.gate_xy, (), rwys[key[1]], s_join[key[1]], radius), key)
            n_ok, tr = _probe(sim, st.flight, plain, wind, env)
            if tr is not None:
                routes[key] = plain
                notes.append(f"base_route: {env_stream_key(env, st.entry_fix, key[1])} via gate "
                             f"{key[0]}: bundled route not flyable; kept its own base route")
        if tr is None:
            kind = "observed" if st.members else "coverage-only"
            notes.append(f"base_route: {env_stream_key(env, st.entry_fix, key[1])} via gate "
                         f"{key[0]} ({kind}): no flyable base route; not charted")
            del routes[key]
            continue
        alts[key] = _node_altitudes(tuple(routes[key]), np.asarray(tr.xyz, dtype=float))
    if not routes:
        return ProcedureChart(name=name, branches=(), transition_graph=tg,
                              unassigned=tuple(unassigned), validation=tuple(notes))

    gate_names = {_ckey(*xy): gid for gid, xy in gate_xy.items()}
    routes, names = _name_nodes(routes, gate_names)
    # One nominal altitude per fix and altitude window (itineraries that fly a fix under
    # different windows keep their own altitude there).
    def alt_key(nd: WaypointNode) -> tuple:
        return (*_ckey(*_xy(nd)), nd.alt_min_ft, nd.alt_max_ft)

    node_alt_w: dict[tuple, list[tuple[float, float]]] = defaultdict(list)
    for key, nodes in routes.items():
        w = len(streams[key].members) + 1.0
        for nd, z in zip(nodes, alts[key], strict=True):
            node_alt_w[alt_key(nd)].append((w, float(z)))
    node_alt = {
        k: sum(w * z for w, z in v) / sum(w for w, _ in v) for k, v in node_alt_w.items()
    }

    # --- compile itineraries to branches (+ delay elements) ----------------------------------
    entry_delays: dict[str, list[float]] = defaultdict(list)
    gate_sides: dict[str, float] = defaultdict(float)
    for st in streams.values():
        entry_delays[st.entry_fix].extend(st.delays)
        gate_sides[st.gate] += sum(st.dogleg_sides)
    # One delay target per entry fix, so its gates and runways publish the same delay geometry
    # wherever their routes coincide.
    gate_target_nm: dict[str, float] = {}
    for gid in gate_xy:
        delays = entry_delays[gate_entry[gid]]
        target_s = float(np.quantile(delays, cfg.stretch_delay_quantile)) if delays else 0.0
        if cfg.stretch and target_s >= cfg.stretch_min_delay_s:
            gate_target_nm[gid] = min(cfg.stretch_max_extra_nm, target_s * cfg.stretch_gs_nm_per_s)
    gate_dogleg: dict[str, tuple[float, float]] = {}  # gate -> (side, d_max)
    for gid in sorted(gate_target_nm):
        cands = sorted(
            (k for k in routes if k[0] == gid
             and math.degrees(_rf_sweep_rad(routes[k])) < cfg.trombone_min_sweep_deg),
            key=weight,
        )
        if not cands:
            continue
        lead = routes[cands[0]]
        votes = gate_sides[gid]
        if votes == 0.0:
            a, b = lead[0], lead[1]
            # default: offset away from the FAF origin
            votes = -((b.x_nm - a.x_nm) * (-a.y_nm) - (b.y_nm - a.y_nm) * (-a.x_nm))
        side = 1.0 if votes > 0.0 else -1.0
        d_max = dogleg_offset_nm(
            lead, rwys[cands[0][1]], s_join[cands[0][1]], radius, gate_target_nm[gid], side, cfg, env
        )
        if d_max is not None:
            gate_dogleg[gid] = (side, d_max)
    # Stretch legs: per entry fix, where the delayed Phase 1 tracks left their direct route.
    gate_legs: dict[str, list[StretchLegPlan]] = defaultdict(list)
    if cfg.delay_fit == "evidence":
        for entry in sorted(set(gate_entry.values())):
            lead_keys = sorted((k for k in routes if k[0] == entry), key=weight)
            if entry not in gate_target_nm or not lead_keys:
                continue
            apexes: list[tuple[XY, float]] = []
            for key in sorted(streams):
                st = streams[key]
                if st.entry_fix != entry:
                    continue
                for (wid, fid), delay in zip(st.members, st.delays, strict=True):
                    if delay < cfg.stretch_min_delay_s:
                        continue
                    xy = tracks[(wid, fid)]
                    direct = _assemble(
                        (float(xy[0, 0]), float(xy[0, 1])), (), rwys[key[1]], s_join[key[1]], radius
                    )
                    apex, dev, extra = delay_apex(xy, sample_route(direct, cfg.sample_step_nm))
                    if dev >= cfg.stretch_leg_min_dev_nm and extra >= cfg.stretch_leg_min_extra_nm:
                        apexes.append((apex, extra))
            origin = gate_xy[entry]
            lk = lead_keys[0]
            trunk = routes[lk]
            trunk_hdg = math.atan2(trunk[1].y_nm - trunk[0].y_nm, trunk[1].x_nm - trunk[0].x_nm)
            clusters = stretch_leg_clusters(origin, apexes, cfg)
            for rank, (bearing, reach, share) in enumerate(clusters):
                kind = "leg" if rank == 0 else f"leg{rank + 1}"
                note = (
                    f"stretch_leg: {entry} {kind}: {len(apexes)} delayed track(s), {share:.0%} of "
                    f"their extra track within {cfg.stretch_leg_tol_deg:.0f} deg of bearing "
                    f"{math.degrees(bearing):.0f} deg"
                )
                if _angle_deg(bearing, trunk_hdg) <= cfg.stretch_leg_tol_deg:
                    # Along the base trunk: that is what a trombone or a dogleg on the trunk
                    # charts, without a second line next to the trunk.
                    notes.append(note + "; along the base trunk, so the turn-on rule charts it")
                    continue
                aim = (origin[0] + reach * math.cos(bearing), origin[1] + reach * math.sin(bearing))
                corners = stretch_leg_stations(
                    origin, aim, _route_length(trunk), rwys[lk[1]], s_join[lk[1]], radius,
                    gate_target_nm[entry], cfg, env, trunk_hdg,
                )
                if not corners:
                    notes.append(note + "; no turn-in point is buildable, leg not charted")
                    continue
                notes.append(note)
                for gid in sorted(g for g in gate_xy if gate_entry[g] == entry and g in gate_target_nm):
                    targets = sorted(r for (g, r) in routes if g == gid)
                    if not targets:
                        continue
                    weights = {r: len(streams[(gid, r)].members) + 0.25 for r in targets}
                    lead_in: tuple[XY, ...] = ()
                    use = corners
                    if gid != entry:
                        m = stretch_leg_merge(gate_xy[gid], origin, aim, cfg)
                        use = [] if m is None else [
                            c for c in corners
                            if _dist(origin, c) >= _dist(origin, m) + cfg.min_leg_nm
                        ]
                        if use and m is not None:
                            lead_in = (m,)
                        else:
                            # No legal merge onto the leg: this gate flies its own leg to the aim.
                            glk = sorted((k for k in routes if k[0] == gid), key=weight)[0]
                            use = stretch_leg_stations(
                                gate_xy[gid], aim, _route_length(routes[glk]), rwys[glk[1]],
                                s_join[glk[1]], radius, gate_target_nm[gid], cfg, env,
                                math.atan2(routes[glk][1].y_nm - routes[glk][0].y_nm,
                                           routes[glk][1].x_nm - routes[glk][0].x_nm),
                            )
                    if not use:
                        continue
                    after = tuple(
                        {r: tuple(v) for r, v in _prefix_tree(c, weights, rwys, s_join, radius, cfg).items()}
                        for c in use
                    )
                    gate_legs[gid].append(StretchLegPlan(kind, lead_in, tuple(use), after))
            if not clusters:
                notes.append(
                    f"stretch_leg: {entry}: {len(apexes)} delayed track(s) left the direct route, "
                    f"no bearing gathers {cfg.stretch_leg_lead_share:.0%} of their extra track; "
                    "delay element chosen by the turn-on rule"
                )
    branches: list[ChartBranch] = []
    fallback: dict[str, tuple[StretchVariant, ...]] = {}
    for key in sorted(routes):
        st = streams[key]
        nodes = tuple(routes[key])
        prof = tuple(node_alt[alt_key(n)] for n in nodes)
        sup, tsup = _transition_support(_nodes_xyz(nodes, prof), env.grid, tg)
        gi = 0 if key[0] == st.entry_fix else int(key[0][len(st.entry_fix):]) - 1
        bid = f"{env_stream_key(env, st.entry_fix, key[1])}_R{gi}"
        stretch: list[StretchVariant] = []
        if key[0] in gate_target_nm:
            target_nm = gate_target_nm[key[0]]
            rwy = rwys[key[1]]
            legs: list[StretchVariant] = []

            def accept(cand: list[WaypointNode], key: RouteKey = key, st: _Stream = st) -> Sequence[WaypointNode] | None:
                done = tier_of(cand, key)
                return done if _probe(sim, st.flight, done, wind, env)[0] else None

            for plan in gate_legs.get(key[0], ()):
                legs += stretch_leg_variants(
                    nodes, plan, rwy, s_join[key[1]], radius, cfg, env, bid, accept
                )
            rule: list[StretchVariant] = []
            if math.degrees(_rf_sweep_rad(nodes)) >= cfg.trombone_min_sweep_deg:
                rule = trombone_variants(
                    nodes, rwy, s_join[key[1]], radius, target_nm, cfg, env, bid
                )
            elif key[0] in gate_dogleg:
                side, d_max = gate_dogleg[key[0]]
                rule = dogleg_variants(
                    nodes, rwy, s_join[key[1]], radius, target_nm, side, cfg, env, bid, d_max=d_max
                )
            rule = [dataclasses.replace(v, nodes=tuple(tier_of(v.nodes, key))) for v in rule]
            rule = [v for v in rule if _probe(sim, st.flight, v.nodes, wind, env)[0]]
            # A fitted leg is the itinerary's delay element; the rule's element is then held
            # back for the replay gate, which publishes it only where a training wave needs it.
            stretch = legs or rule
            if legs and rule:
                fallback[bid] = tuple(rule)
        branches.append(
            ChartBranch(
                branch_id=bid,
                entry_fix=st.entry_fix,
                nodes=nodes,
                support_count=len(st.members),
                wave_ids=tuple(sorted({wid for wid, _ in st.members})),
                median_delay_s=float(np.median(st.delays)) if st.delays else 0.0,
                alt_profile_ft=prof,
                transition_support=sup,
                turn_support=tsup,
                runway=key[1],
                stretch=tuple(stretch),
            )
        )

    chart = ProcedureChart(
        name=name,
        branches=tuple(branches),
        transition_graph=tg,
        unassigned=tuple(unassigned),
        validation=tuple(notes),
    )
    log: list[PruningDecision] = []
    if cfg.replay_gate and feasible:
        chart, log = gate_delay_elements(
            chart,
            [waves_by_id[w] for w in feasible],
            env,
            sim,
            cfg,
            seq,
            solve=solve_wave_on_chart,
            hold_radius_nm=cfg.radius_factor * min_turn_radius_nm(cfg.hold_cas_kt, 11_000.0),
            fallback=fallback,
        )
    chart = dataclasses.replace(chart, pruning_log=tuple(log))
    chart = dataclasses.replace(chart, graph=build_route_graph(chart, names))
    for run in duplicate_runs(chart, cfg):
        chart = dataclasses.replace(chart, validation=(*chart.validation, f"duplicate_parallel: {run}"))
    return _with_geometry_violations(chart, env, cfg.max_cas_kt)


# ---------------------------------------------------------------------------
# Replay gating of delay elements
# ---------------------------------------------------------------------------


def delay_element_groups(chart: ProcedureChart) -> dict[str, list[tuple[str, str]]]:
    """Delay elements of ``chart`` as ``element id -> [(branch id, kind)]``.

    A stretch leg is one element for every itinerary that leaves the same entry gate along
    it. A dogleg's offset fixes sit on a trunk leg, so every itinerary over that leg shares
    one element. A trombone is one element for the itineraries that fly the same extended
    turn-on (feeders that merged upstream). A hold belongs to its itinerary.
    """
    keyed: dict[tuple, list[tuple[str, str]]] = defaultdict(list)
    for b in chart.branches:
        own = {_ckey(*_xy(n)) for n in b.nodes}
        for kind in sorted({v.kind for v in b.stretch}):
            key: tuple = (kind, b.branch_id)
            top = max((v for v in b.stretch if v.kind == kind), key=lambda v: v.extra_nm)
            if kind == "dogleg":
                fix = next((n for n in top.nodes if n.ident == "S"), None)
                if fix is not None:
                    key = (kind, b.entry_fix, *_ckey(*_xy(fix)))
            elif kind == "trombone":
                added = tuple(sorted({_ckey(*_xy(n)) for n in top.nodes} - own))
                if added:
                    key = (kind, b.runway, added)
            elif kind.startswith("leg"):
                # The charted line: the straight leg into the turn-in corner.
                i = next((i for i, n in enumerate(top.nodes) if n.ident == "SIN"), 0)
                if i:
                    a, c = top.nodes[i - 1], top.nodes[i]
                    hdg = math.atan2(c.y_nm - a.y_nm, c.x_nm - a.x_nm)
                    off = -math.sin(hdg) * c.x_nm + math.cos(hdg) * c.y_nm
                    key = (kind, b.entry_fix, round(math.degrees(hdg), 1) + 0.0, round(off, 1) + 0.0)
            keyed[key].append((b.branch_id, kind))
    out: dict[str, list[tuple[str, str]]] = {}
    for members in keyed.values():
        members.sort()
        out[f"{'+'.join(bid for bid, _ in members)}:{members[0][1]}"] = members
    return dict(sorted(out.items()))


def _without_stretch(chart: ProcedureChart, members: Sequence[tuple[str, str]]) -> ProcedureChart:
    drop = set(members)
    return dataclasses.replace(
        chart,
        branches=tuple(
            dataclasses.replace(
                b, stretch=tuple(v for v in b.stretch if (b.branch_id, v.kind) not in drop)
            )
            for b in chart.branches
        ),
    )


def gate_delay_elements(
    chart: ProcedureChart,
    waves: Sequence[ArrivalWave],
    env: TmaEnvironment,
    sim: Any,
    cfg: RouteGraphConfig,
    seq: ChartSequencerConfig,
    *,
    solve: Callable[..., Any],
    hold_radius_nm: float,
    fallback: dict[str, tuple[StretchVariant, ...]] | None = None,
) -> tuple[ProcedureChart, list[PruningDecision]]:
    """Gate delay elements on training replay.

    1. Replay every wave on the chart with its stretch elements.
    2. If a wave is incomplete and ``fallback`` holds further elements (branch id ->
       variants; the turn-on rule's trombone or dogleg behind a fitted stretch leg), add them
       on the streams of that wave and keep the elements flown in a recovered wave.
    3. If a wave is still incomplete, publish a bounded hold on the streams of that wave and
       keep it only on streams where it recovers a wave.
    4. Only with ``cfg.prune_delay_elements``: drop every element no completed replay flies;
       for the others, drop it when the waves that fly it stay complete without it and the
       worst per-wave ops cost rises by at most ``max_degradation_frac`` against the original
       replay.
    Waves that stay incomplete are reported in the log as ``replay:<wave id>``.
    """
    log: list[PruningDecision] = []
    by_id = {w.wave_id: w for w in waves}

    def replay(ch: ProcedureChart, ids: Sequence[str]) -> dict[str, Any]:
        return {wid: solve(by_id[wid], ch, env, sim, config=seq) for wid in ids}

    def used(sols: dict[str, Any]) -> dict[tuple[str, str], set[str]]:
        out: dict[tuple[str, str], set[str]] = defaultdict(set)
        for wid, sol in sols.items():
            if not sol.chart_only_feasible:
                continue
            for lv in sol.assigned_levers.values():
                if lv.kind == "stretch":
                    out[(lv.branch_id, lv.stretch_kind)].add(wid)
        return out

    def streams_of(ids: Sequence[str]) -> set[tuple[str, str]]:
        return {
            (f.entry_fix, f.runway if env_is_multi_runway(env) else "")
            for wid in ids
            for f in by_id[wid].flights
        }

    sols = replay(chart, sorted(by_id))
    failed = sorted(wid for wid, s in sols.items() if not s.chart_only_feasible)
    if failed and fallback:
        fail_streams = streams_of(failed)
        with_fb = dataclasses.replace(
            chart,
            branches=tuple(
                dataclasses.replace(b, stretch=(*b.stretch, *fallback[b.branch_id]))
                if b.branch_id in fallback and (b.entry_fix, b.runway) in fail_streams
                else b
                for b in chart.branches
            ),
        )
        retry = replay(with_fb, failed)
        recovered = sorted(wid for wid, s in retry.items() if s.chart_only_feasible)
        flown = used(retry)
        fb_kinds = {(bid, v.kind) for bid, vs in fallback.items() for v in vs}
        by_branch = {b.branch_id: b for b in with_fb.branches}
        keep: set[tuple[str, str]] = set()
        for gid, members in delay_element_groups(with_fb).items():
            added = [m for m in members if m in fb_kinds]
            if not added:
                continue
            waves_flown = tuple(sorted(set().union(*(flown.get(m, set()) for m in added))))
            lead = by_branch[added[0][0]]
            if waves_flown:
                keep.update(added)
            log.append(
                PruningDecision(
                    gid, lead.entry_fix, sum(by_branch[bid].support_count for bid, _ in added),
                    waves_flown, pruned=not waves_flown,
                    reason=(f"kept: flown in recovered wave(s) {', '.join(waves_flown)}"
                            if waves_flown else
                            "not published: not flown in any recovered training wave"
                            if recovered else
                            "not published: it did not recover any incomplete training wave"),
                    runway=lead.runway,
                )
            )
        if keep:
            chart = dataclasses.replace(
                with_fb,
                branches=tuple(
                    dataclasses.replace(
                        b,
                        stretch=tuple(
                            v for v in b.stretch
                            if (b.branch_id, v.kind) not in fb_kinds or (b.branch_id, v.kind) in keep
                        ),
                    )
                    for b in with_fb.branches
                ),
            )
            sols.update({wid: retry[wid] for wid in recovered})
            failed = sorted(wid for wid, s in sols.items() if not s.chart_only_feasible)
    if failed and cfg.hold:
        fail_streams = streams_of(failed)
        with_hold = dataclasses.replace(
            chart,
            branches=tuple(
                dataclasses.replace(
                    b, stretch=(*b.stretch, *hold_variants(b.nodes, hold_radius_nm, cfg, env, b.branch_id))
                )
                if (b.entry_fix, b.runway) in fail_streams
                else b
                for b in chart.branches
            ),
        )
        retry = replay(with_hold, failed)
        recovered = sorted(wid for wid, s in retry.items() if s.chart_only_feasible)
        flown = {k for k in used(retry) if k[1] == "hold"}
        if recovered:
            chart = dataclasses.replace(
                with_hold,
                branches=tuple(
                    b
                    if (b.branch_id, "hold") in flown
                    else dataclasses.replace(b, stretch=tuple(v for v in b.stretch if v.kind != "hold"))
                    for b in with_hold.branches
                ),
            )
            sols.update(retry)
        for b in with_hold.branches:
            if any(v.kind == "hold" for v in b.stretch):
                kept = bool(recovered) and (b.branch_id, "hold") in flown
                log.append(
                    PruningDecision(
                        f"{b.branch_id}:hold", b.entry_fix, b.support_count, tuple(failed),
                        pruned=not kept,
                        reason=(f"kept: hold flown in recovered wave(s) {', '.join(recovered)}"
                                if kept else
                                "pruned: hold did not recover any incomplete training wave"
                                if not recovered else "pruned: hold not flown in any recovered wave"),
                        runway=b.runway,
                    )
                )

    for wid in sorted(wid for wid, s in sols.items() if not s.chart_only_feasible):
        log.append(PruningDecision(f"replay:{wid}", "", 0, (wid,), False,
                                   "training wave incomplete on the chart: "
                                   + "; ".join(str(r) for r in sols[wid].feasibility.reasons[:2])))
    if not cfg.prune_delay_elements:
        return chart, log
    base_cost = {wid: float(s.j_ops) for wid, s in sols.items() if s.chart_only_feasible}
    use = used(sols)
    by_branch = {b.branch_id: b for b in chart.branches}
    groups = delay_element_groups(chart)
    order = sorted(groups, key=lambda g: (sum(by_branch[bid].support_count for bid, _ in groups[g]), g))
    for gid in order:
        members = groups[gid]
        kind = members[0][1]
        if kind == "hold":
            continue  # holds were just gated on recovery above
        lead = by_branch[members[0][0]]
        support = sum(by_branch[bid].support_count for bid, _ in members)
        affected = tuple(sorted(set().union(*(use.get(m, set()) for m in members))))

        def decide(pruned: bool, reason: str, records: tuple = (), worst: float | None = None,
                   gid: str = gid, lead: ChartBranch = lead, support: int = support,
                   affected: tuple[str, ...] = affected) -> None:
            log.append(PruningDecision(gid, lead.entry_fix, support, affected, pruned, reason,
                                       records, worst, runway=lead.runway))

        if not affected:
            chart = _without_stretch(chart, members)
            decide(True, "pruned: not flown in any completed training replay")
            continue
        reduced = _without_stretch(chart, members)
        re = replay(reduced, affected)
        records = tuple(
            WaveReplayRecord(wid, True, base_cost.get(wid), bool(re[wid].chart_only_feasible),
                             float(re[wid].j_ops) if re[wid].chart_only_feasible else None)
            for wid in affected
        )
        if not all(r.reduced_ok for r in records):
            decide(False, "kept: removing it makes a training wave chart-infeasible", records)
            continue
        worst = max(
            (r.reduced_cost - r.baseline_cost) / max(abs(r.baseline_cost), 1e-9)
            for r in records
            if r.reduced_cost is not None and r.baseline_cost is not None
        )
        if worst > cfg.max_degradation_frac:
            decide(False, f"kept: removing it degrades a wave's ops cost by {worst:+.1%}", records, worst)
            continue
        chart = reduced
        sols.update(re)
        use = used(sols)
        decide(True, f"pruned: all {len(affected)} wave(s) replay feasibly without it; "
                     f"worst per-wave ops cost change {worst:+.1%}", records, worst)
    return chart, log


# ---------------------------------------------------------------------------
# Graph view of a chart, and structure metrics that also work on branch-list charts
# ---------------------------------------------------------------------------


def build_route_graph(
    chart: ProcedureChart, names: dict[tuple, tuple[str, str]] | None = None
) -> RouteGraph:
    """Distinct nodes and edges of ``chart``'s branches (fixes are identified by position)."""
    names = names or {}
    nodes: dict[tuple, GraphNode] = {}
    edges: dict[tuple, dict[str, Any]] = {}
    itins: list[Itinerary] = []
    elements: list[DelayElement] = []
    for b in chart.branches:
        keys = [_ckey(*_xy(n)) for n in b.nodes]
        prof = b.alt_profile_ft if b.alt_profile_ft is not None else (math.nan,) * len(keys)
        for i, (k, nd) in enumerate(zip(keys, b.nodes, strict=True)):
            default = "entry" if i == 0 else "faf" if i == len(keys) - 1 else "fix"
            ident, role = names.get(k, (nd.ident or f"N{len(nodes)}", default))
            nodes.setdefault(k, GraphNode(ident, k[0], k[1], role, float(prof[i])))
        eids = []
        for a, c, nd0, nd1 in zip(keys, keys[1:], b.nodes, b.nodes[1:], strict=False):
            e = edges.setdefault(
                (a, c), {"kind": nd1.kind, "len": leg_length_nm(nd0, nd1), "its": [], "sup": 0}
            )
            e["its"].append(b.branch_id)
            e["sup"] += b.support_count
            eids.append(f"{nodes[a].ident}>{nodes[c].ident}")
        itins.append(
            Itinerary(
                b.branch_id, b.entry_fix, b.runway, nodes[keys[0]].ident,
                tuple(nodes[k].ident for k in keys), tuple(eids), b.support_count,
                b.support_count > 0, _route_length(b.nodes),
            )
        )
    by_branch = {b.branch_id: b for b in chart.branches}
    for gid, members in delay_element_groups(chart).items():
        vs = [v for bid, kind in members for v in by_branch[bid].stretch if v.kind == kind]
        elements.append(
            DelayElement(gid, tuple(bid for bid, _ in members), members[0][1],
                         len({v.ident.rsplit(":", 1)[-1] for v in vs}), max(v.extra_nm for v in vs))
        )
    return RouteGraph(
        nodes=tuple(nodes[k] for k in sorted(nodes)),
        edges=tuple(
            GraphEdge(f"{nodes[a].ident}>{nodes[c].ident}", nodes[a].ident, nodes[c].ident,
                      e["kind"], float(e["len"]), tuple(e["its"]), int(e["sup"]))
            for (a, c), e in sorted(edges.items())
        ),
        itineraries=tuple(itins),
        delay_elements=tuple(elements),
    )


def _leg_keys(nodes: Sequence[WaypointNode]) -> list[tuple]:
    return [
        (*_ckey(*_xy(a)), *_ckey(*_xy(b)), b.kind)
        for a, b in zip(nodes, nodes[1:], strict=False)
    ]


def duplicate_runs(chart: ProcedureChart, cfg: RouteGraphConfig | None = None) -> list[str]:
    """Sustained close-parallel runs between legs that are *not* shared (acceptance gate).

    Compares, for every pair of branches, the portions that are not the same charted legs.
    Legs from the tangent node onward are locked to their runway and are skipped when the two
    branches land on different runways.
    """
    cfg = cfg or RouteGraphConfig()
    out: list[str] = []
    brs = sorted(chart.branches, key=lambda b: b.branch_id)
    legs = {b.branch_id: _leg_keys(b.nodes) for b in brs}

    def chunks(b: ChartBranch, other: ChartBranch) -> list[Sampled]:
        shared = set(legs[other.branch_id])
        stop = len(b.nodes) - 1 if b.runway == other.runway else _tail_start(b.nodes)
        res: list[Sampled] = []
        run: list[WaypointNode] = []
        for i in range(stop):
            if legs[b.branch_id][i] in shared:
                if len(run) >= 2:
                    res.append(sample_route(run, cfg.sample_step_nm))
                run = []
            else:
                run = run or [b.nodes[i]]
                run.append(b.nodes[i + 1])
        if len(run) >= 2:
            res.append(sample_route(run, cfg.sample_step_nm))
        return res

    for a, b in itertools.combinations(brs, 2):
        total = 0.0
        for ca in chunks(a, b):
            for cb in chunks(b, a):
                total += sum(r[1] - r[0] for r in matched_runs(ca, cb, cfg))
        if total >= cfg.match_min_run_nm:
            out.append(f"{a.branch_id} ~ {b.branch_id}: {total:.1f} NM close-parallel, not shared")
    return out


def overlap_breakdown(
    chart: ProcedureChart, tol_nm: float = 2.0, heading_deg: float = 25.0
) -> dict[str, tuple[float, float]]:
    """Where the residual overlap of the distinct legs sits: ``part -> (overlap NM, total NM)``.

    Parts: ``entry`` (first leg from the gate), ``connector`` (between it and the tangent
    node) and ``runway`` (turn-on arc and final, locked to their runway). Overlap is track
    within ``tol_nm`` and ``heading_deg`` of a leg counted earlier (higher support first).
    """
    legs: dict[tuple, tuple[str, Sampled]] = {}
    for b in sorted(chart.branches, key=lambda b: (-b.support_count, b.branch_id)):
        t = _tail_start(b.nodes)
        for i, (k, a, c) in enumerate(zip(_leg_keys(b.nodes), b.nodes, b.nodes[1:], strict=False)):
            part = "runway" if i >= t else "entry" if i == 0 else "connector"
            legs.setdefault(k, (part, sample_route((a, c), 0.25)))
    acc_p, acc_h = np.zeros((0, 2)), np.zeros(0)
    out = {"entry": [0.0, 0.0], "connector": [0.0, 0.0], "runway": [0.0, 0.0]}
    for part, (pts, s_, hdg) in legs.values():
        seg = np.r_[np.diff(s_), 0.0]
        dup = np.zeros(len(pts), dtype=bool)
        if len(acc_p):
            d = np.hypot(pts[:, None, 0] - acc_p[None, :, 0], pts[:, None, 1] - acc_p[None, :, 1])
            dh = np.abs(np.remainder(hdg[:, None] - acc_h[None, :] + np.pi, 2 * np.pi) - np.pi)
            dup = ((d <= tol_nm) & (dh <= math.radians(heading_deg))).any(axis=1)
        out[part][0] += float(seg[dup].sum())
        out[part][1] += float(seg.sum())
        acc_p = np.vstack([acc_p, pts])
        acc_h = np.r_[acc_h, hdg]
    return {k: (v[0], v[1]) for k, v in out.items()}


_CROSS_RE = re.compile(r"cross at \((-?[\d.]+), (-?[\d.]+)\) NM")


def crossing_sites(chart: ProcedureChart, tol_nm: float = 1.0) -> list[tuple[float, float, int]]:
    """Distinct places where ``chart`` has a ``crossing_altitude`` finding.

    One physical crossing of two shared edges is reported once per pair of itineraries that
    use them; this groups findings within ``tol_nm`` into ``(x, y, n_findings)`` sites.
    """
    pts = sorted(
        (float(m.group(1)), float(m.group(2)))
        for msg in chart.validation
        if msg.startswith("crossing_altitude:") and (m := _CROSS_RE.search(msg))
    )
    sites: list[list[float]] = []
    for x, y in pts:
        for site in sites:
            if math.hypot(x - site[0], y - site[1]) <= tol_nm:
                site[2] += 1
                break
        else:
            sites.append([x, y, 1])
    return [(x, y, int(n)) for x, y, n in sites]


def topology_signature(chart: ProcedureChart, *, names: bool = False) -> tuple:
    """Order-free description of a chart's routes and delay geometry (for invariance checks)."""

    def sig(nodes: Sequence[WaypointNode]) -> tuple:
        return tuple(
            (n.kind, round(n.x_nm, 3), round(n.y_nm, 3), n.alt_min_ft, n.alt_max_ft,
             n.ident if names else "")
            for n in nodes
        )

    return tuple(
        sorted(
            (b.branch_id, sig(b.nodes), tuple(sorted((v.ident, sig(v.nodes)) for v in b.stretch)))
            for b in chart.branches
        )
    )


def structure_metrics(
    chart: ProcedureChart, tols_nm: Sequence[float] = (1.0, 2.0, 3.0), heading_deg: float = 25.0
) -> dict[str, Any]:
    """Size of the charted structure, comparable between branch-list and route-graph charts.

    ``itinerary_nm`` sums every branch end to end; ``edge_nm`` counts each distinct leg once;
    ``distinct_nm[tol]`` additionally discounts legs running within ``tol`` NM and
    ``heading_deg`` of a leg already counted (higher-support branches first).
    ``shared_fixes`` counts fixes upstream of the join that more than one branch uses.
    ``delay_nm`` is the extra charted geometry of the delay elements.
    """
    seen: dict[tuple, tuple[WaypointNode, WaypointNode]] = {}
    order = sorted(chart.branches, key=lambda b: (-b.support_count, b.branch_id))
    for b in order:
        for k, a, c in zip(_leg_keys(b.nodes), b.nodes, b.nodes[1:], strict=False):
            seen.setdefault(k, (a, c))
    delay: dict[tuple, tuple[WaypointNode, WaypointNode]] = {}
    for b in order:
        for v in b.stretch:
            for k, a, c in zip(_leg_keys(v.nodes), v.nodes, v.nodes[1:], strict=False):
                if k not in seen:
                    delay.setdefault(k, (a, c))
    samples = [sample_route(leg, 0.25) for leg in seen.values()]
    rad = math.radians(heading_deg)

    def footprint(
        legs: list[Sampled], tol: float, acc: tuple[NDArray[np.float64], NDArray[np.float64]]
    ) -> tuple[float, tuple[NDArray[np.float64], NDArray[np.float64]]]:
        acc_p, acc_h = acc
        total = 0.0
        for pts, s_, hdg in legs:
            seg = np.r_[np.diff(s_), 0.0]
            if len(acc_p):
                d = np.hypot(
                    pts[:, None, 0] - acc_p[None, :, 0], pts[:, None, 1] - acc_p[None, :, 1]
                )
                dh = np.abs(np.remainder(hdg[:, None] - acc_h[None, :] + np.pi, 2 * np.pi) - np.pi)
                dup = ((d <= tol) & (dh <= rad)).any(axis=1)
            else:
                dup = np.zeros(len(pts), dtype=bool)
            total += float(seg[~dup].sum())
            acc_p = np.vstack([acc_p, pts])
            acc_h = np.r_[acc_h, hdg]
        return total, (acc_p, acc_h)

    empty = (np.zeros((0, 2)), np.zeros(0))
    distinct: dict[float, float] = {}
    for tol in tols_nm:
        distinct[float(tol)] = footprint(samples, float(tol), empty)[0]
    # Delay elements: charted track that is not within 1 NM of the base structure or of a
    # variant already counted (variants of one element overlap each other by construction).
    _, base_acc = footprint(samples, 1.0, empty)
    delay_nm = footprint([sample_route(leg, 0.25) for leg in delay.values()], 1.0, base_acc)[0]
    fix_use: Counter[tuple] = Counter()
    for b in chart.branches:
        for n in b.nodes[1:-2]:
            fix_use[_ckey(*_xy(n))] += 1
    return {
        "branches": len(chart.branches),
        "itinerary_nm": float(sum(_route_length(b.nodes) for b in chart.branches)),
        "edges": len(seen),
        "edge_nm": float(sum(leg_length_nm(a, c) for a, c in seen.values())),
        "distinct_nm": distinct,
        "nodes": len({_ckey(*_xy(n)) for b in chart.branches for n in b.nodes}),
        "shared_fixes": sum(1 for v in fix_use.values() if v > 1),
        "delay_elements": len(delay_element_groups(chart)),
        "delay_nm": float(delay_nm),
        "duplicate_runs": len(duplicate_runs(chart)),
    }
