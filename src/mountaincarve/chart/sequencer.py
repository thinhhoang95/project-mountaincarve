"""Chart-bound inner sequencer (on-chart levers only) and hand-designed baseline (plan §4.2, §6 M1).

Explicitly distinguishes:
- ``turn_in_node``: transitions/turn-ins permitted only at discrete charted waypoints.
- ``turn_in_distance``: aircraft may turn in continuously at along-track distance
  ``s_turn`` along a charted sequencing leg toward the merge/final.

Levers are on-chart by construction: a flight may use a branch only if it enters within
``entry_capture_nm`` of the charted IF, flies ENTRY -> first charted fix, then follows
charted legs (RF arcs preserved) up to an optional turn-in, after which it flies direct to
the charted intercept fix and on along the charted tail. Each chosen lever is recorded in
``ChartWaveSolution.assigned_levers``.

Reports complete chart-only waves, incomplete chart-only waves, and any optional
off-chart tactical interventions separately (plan §3.2, §4.2).
"""

from __future__ import annotations

import dataclasses
import math
from dataclasses import dataclass
from typing import Literal

import numpy as np
from numpy.typing import NDArray

from mountaincarve.chart.extract import ChartBranch, ProcedureChart
from mountaincarve.chart.validate import validate_branch, validate_chart
from mountaincarve.env import (
    FAF_SPACING_TOL_S,
    ArrivalFlight,
    ArrivalWave,
    FeasibilityReport,
    RunwaySpec,
    TmaEnvironment,
    Trajectory4D,
    check_faf_gate,
    check_keep_outs,
    check_trajectory_against_scheduled,
    check_wave_feasibility,
    count_crossings_against,
    env_is_multi_runway,
    env_runway_ident,
    env_runway_spec,
    env_same_runway,
    env_stream_key,
    flight_ops_cost,
    wave_occupancy,
    wave_ops_cost,
)
from mountaincarve.inner.cps import cps_candidates, separation_time, target_slot
from mountaincarve.inner.sequencer import SequencerConfig, solve_wave
from mountaincarve.inner.simulator import StrangetideSimulator, WaypointNode, leg_heading, min_turn_radius_nm, tangent_final

TurnInMode = Literal["turn_in_node", "turn_in_distance"]
_TURN_IN_MODES: tuple[str, ...] = ("turn_in_node", "turn_in_distance")
LeverKind = Literal["full", "node", "distance", "stretch"]

CHART_CAS_OPTIONS_KT: tuple[float, ...] = (200.0, 220.0, 240.0, 260.0, 280.0)


@dataclass(frozen=True)
class ChartSequencerConfig:
    """Configuration for the Phase 2 chart-bound sequencer."""

    turn_in_mode: TurnInMode = "turn_in_node"
    beam_width: int = 3
    cps: int = 2
    allow_off_chart_fallback: bool = False
    seed: int = 0
    # A flight may use a branch chart-only only if it enters this close to the charted IF.
    entry_capture_nm: float = 6.0
    # Turn-in levers are skipped if the track change at the intercept fix exceeds this ...
    max_intercept_turn_deg: float = 90.0
    # ... or if the charted leg into JOIN meets the final course at a larger angle.
    max_join_angle_deg: float = 30.0
    # Fractions of the designated sequencing leg sampled in ``turn_in_distance`` mode.
    turn_in_fractions: tuple[float, ...] = (0.25, 0.5, 0.75)
    min_turn_in_leg_nm: float = 0.5


@dataclass(frozen=True)
class ChartLever:
    """One on-chart lever: branch, turn-in point, speed, and the entry connector length."""

    branch_id: str
    kind: LeverKind
    cas_kt: float
    entry_offset_nm: float = 0.0
    turn_in_node: str = ""  # ident of the charted node left at ("node" kind)
    turn_in_leg: str = ""  # "FROM->TO" idents of the designated leg ("distance" kind)
    turn_in_fraction: float | None = None  # fraction along ``turn_in_leg``
    stretch_ident: str = ""  # ``StretchVariant.ident`` flown ("stretch" kind)
    stretch_kind: str = ""  # "leg" | "trombone" | "dogleg" | "hold"


@dataclass(frozen=True)
class ChartWaveSolution:
    """Result of sequencing one wave on a discrete ``ProcedureChart``."""

    wave_id: str
    chart_name: str
    turn_in_mode: TurnInMode
    chart_only_feasible: bool  # primary gate (plan §3.2, §4.2, §6 M1)
    feasible_with_fallback: bool
    n_off_chart_interventions: int
    trajectories: dict[str, Trajectory4D]
    assigned_branches: dict[str, str]
    feasibility: FeasibilityReport
    j_ops: float
    drho: NDArray[np.float64]
    sequence_order: tuple[str, ...]  # realized FAF order
    n_sim_calls: int = 0
    assigned_levers: dict[str, ChartLever] = dataclasses.field(default_factory=dict)


# ---------------------------------------------------------------------------
# Lever geometry (pure functions on charted branches)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class _Route:
    """A node route plus the lever description that produced it (CAS is added later)."""

    nodes: tuple[WaypointNode, ...]
    kind: LeverKind
    turn_in_node: str = ""
    turn_in_leg: str = ""
    turn_in_fraction: float | None = None
    stretch_ident: str = ""
    stretch_kind: str = ""


def _heading_deg(x0: float, y0: float, x1: float, y1: float) -> float:
    """Track angle (degrees) of the chord, measured from +x (the inbound course)."""
    return math.degrees(math.atan2(y1 - y0, x1 - x0))


def _angle_diff_deg(a: float, b: float) -> float:
    return abs((a - b + 180.0) % 360.0 - 180.0)


def _rf_tangent_deg(rf: WaypointNode, x: float, y: float) -> float:
    """Direction of travel on the arc of ``rf`` at the point ``(x, y)``."""
    rx, ry = x - float(rf.center_x_nm or 0.0), y - float(rf.center_y_nm or 0.0)
    tx, ty = (-ry, rx) if rf.turn_left else (ry, -rx)
    return math.degrees(math.atan2(ty, tx))


def _anchor_index(nodes: tuple[WaypointNode, ...]) -> int:
    """Index of the charted intercept fix: the last upstream node before JOIN.

    If that node is an RF arc end, the anchor is the arc's tangent point instead, so a
    direct-to never replaces an arc by a chord.
    """
    idx = len(nodes) - 3
    if idx >= 1 and nodes[idx].kind == "RF":
        return idx - 1
    return idx


def _leave_heading_deg(nodes: tuple[WaypointNode, ...], idx: int) -> float:
    """Track direction of the charted leg leaving ``nodes[idx]``."""
    here, nxt = nodes[idx], nodes[idx + 1]
    if nxt.kind == "RF" and nxt.center_x_nm is not None:
        return _rf_tangent_deg(nxt, here.x_nm, here.y_nm)
    return _heading_deg(here.x_nm, here.y_nm, nxt.x_nm, nxt.y_nm)


def _entry_node(flight: ArrivalFlight) -> WaypointNode:
    return WaypointNode(flight.entry_x_nm, flight.entry_y_nm, kind="IF", ident="ENTRY")


def entry_offset_nm(flight: ArrivalFlight, branch: ChartBranch) -> float:
    """Distance from the flight's entry point to the branch's charted IF."""
    if_node = branch.nodes[0]
    return math.hypot(flight.entry_x_nm - if_node.x_nm, flight.entry_y_nm - if_node.y_nm)


def _entry_prefix(
    entry: WaypointNode, nodes: tuple[WaypointNode, ...], offset_nm: float
) -> tuple[WaypointNode, ...]:
    """Build the on-chart entry prefix preserving RF tangency when ``nodes[2]`` is an RF arc.

    When a flight enters offset from the charted IF ``nodes[0]`` and ``nodes[0] -> nodes[1]``
    is the tangent entry leg into an RF arc ``nodes[2]``, replacing ``nodes[0]`` directly
    with ``entry`` rotates the inbound leg and breaks RF tangency in Strangetide. Instead,
    project ``entry`` forward onto ``nodes[0] -> nodes[1]`` at a smooth ~30 deg intercept
    so ``EINT -> nodes[1]`` stays collinear with the charted tangent leg.
    """
    if offset_nm <= 0.15 or len(nodes) < 3 or nodes[2].kind != "RF":
        return (entry,)
    n0, n1 = nodes[0], nodes[1]
    vx, vy = n1.x_nm - n0.x_nm, n1.y_nm - n0.y_nm
    seg_len = math.hypot(vx, vy)
    if seg_len < 2.0:
        return (entry,)
    ux, uy = vx / seg_len, vy / seg_len
    dx, dy = entry.x_nm - n0.x_nm, entry.y_nm - n0.y_nm
    along = dx * ux + dy * uy
    perp = abs(-dx * uy + dy * ux)
    # Advance along n0->n1 for a ~30 deg intercept while keeping >= 2.5 NM straight before RF
    min_rem = min(2.5, 0.4 * seg_len)
    s_int = min(seg_len - min_rem, max(0.0, along + perp * math.sqrt(3.0)))
    ix, iy = n0.x_nm + s_int * ux, n0.y_nm + s_int * uy
    if math.hypot(ix - entry.x_nm, iy - entry.y_nm) < 0.5:
        return (entry,)
    return (entry, WaypointNode(ix, iy, kind="TF", ident="EINT"))


def _routes_for_branch(
    flight: ArrivalFlight,
    branch: ChartBranch,
    cfg: ChartSequencerConfig,
    *,
    runway: RunwaySpec | None = None,
) -> list[_Route]:
    """On-chart node routes of ``branch`` for ``flight`` under the configured mode."""
    nodes = branch.nodes
    if len(nodes) < 3 or nodes[1].kind == "RF":
        return []
    off = entry_offset_nm(flight, branch)
    if off > cfg.entry_capture_nm:
        return []
    entry = _entry_node(flight)
    head = _entry_prefix(entry, nodes, off)
    routes = [_Route((*head, *nodes[1:]), "full")]
    # Charted delay elements (route-graph charts): each variant is a complete on-chart route.
    for var in getattr(branch, "stretch", ()):
        if len(var.nodes) < 3 or var.nodes[1].kind == "RF":
            continue
        routes.append(
            _Route(
                (*_entry_prefix(entry, var.nodes, off), *var.nodes[1:]),
                "stretch",
                turn_in_fraction=float(var.fraction),
                stretch_ident=var.ident,
                stretch_kind=var.kind,
            )
        )

    anchor = _anchor_index(nodes)
    if anchor < 2:  # no upstream waypoint to leave at
        return routes
    # Turn-ins are only offered if the charted geometry into JOIN is legal.
    join_in = math.degrees(leg_heading(nodes[-3], nodes[-2], at_end=True))
    rwy_course_deg = math.degrees(runway.course_rad) if runway is not None else 0.0
    if _angle_diff_deg(join_in, rwy_course_deg) > cfg.max_join_angle_deg + 1e-6:
        return routes
    out_heading = _leave_heading_deg(nodes, anchor)
    a = nodes[anchor]
    tail = nodes[anchor:]

    def _legal(px: float, py: float) -> bool:
        if math.hypot(a.x_nm - px, a.y_nm - py) < cfg.min_turn_in_leg_nm:
            return False
        track = _heading_deg(px, py, a.x_nm, a.y_nm)
        return _angle_diff_deg(track, out_heading) <= cfg.max_intercept_turn_deg + 1e-6

    # Node levers: leave at charted node k (an RF end is only reached after the full arc).
    # k == anchor - 1 is the charted leg to the intercept fix itself (a no-op).
    node_routes: list[_Route] = []
    for k in range(1, anchor - 1):
        nd = nodes[k]
        if _legal(nd.x_nm, nd.y_nm):
            node_routes.append(
                _Route((*head, *nodes[1 : k + 1], *tail), "node", turn_in_node=nd.ident)
            )

    if cfg.turn_in_mode == "turn_in_node":
        return routes + node_routes

    # Distance levers: designated leg = longest charted TF leg upstream of the anchor that is
    # neither the entry connector nor an RF arc.
    best_i = -1
    best_len = 0.0
    for i in range(2, anchor):
        if nodes[i].kind != "TF":
            continue
        length = math.hypot(nodes[i].x_nm - nodes[i - 1].x_nm, nodes[i].y_nm - nodes[i - 1].y_nm)
        if length > best_len:
            best_i, best_len = i, length
    if best_i < 0:
        return routes + node_routes  # no eligible leg: fall back to the node levers
    p0, p1 = nodes[best_i - 1], nodes[best_i]
    leg = f"{p0.ident}->{p1.ident}"
    dist_routes: list[_Route] = []
    for frac in cfg.turn_in_fractions:
        if not 0.0 < frac < 1.0:
            continue
        px = p0.x_nm + frac * (p1.x_nm - p0.x_nm)
        py = p0.y_nm + frac * (p1.y_nm - p0.y_nm)
        if not _legal(px, py):
            continue
        turn = WaypointNode(px, py, kind="TF", ident="TURNIN")
        dist_routes.append(
            _Route(
                (*head, *nodes[1:best_i], turn, *tail),
                "distance",
                turn_in_leg=leg,
                turn_in_fraction=float(frac),
            )
        )
    return routes + dist_routes


def chart_levers_for_flight(
    flight: ArrivalFlight,
    branches: list[ChartBranch],
    cfg: ChartSequencerConfig,
    *,
    runway: RunwaySpec | None = None,
) -> list[tuple[ChartLever, tuple[WaypointNode, ...]]]:
    """Enumerate on-chart ``(lever, nodes)`` pairs (route x CAS) for one flight."""
    if cfg.turn_in_mode not in _TURN_IN_MODES:
        raise ValueError(f"unknown turn_in_mode {cfg.turn_in_mode!r}; expected {_TURN_IN_MODES}")
    out: list[tuple[ChartLever, tuple[WaypointNode, ...]]] = []
    for br in branches:
        off = entry_offset_nm(flight, br)
        for r in _routes_for_branch(flight, br, cfg, runway=runway):
            for cas in CHART_CAS_OPTIONS_KT:
                lever = ChartLever(
                    branch_id=br.branch_id,
                    kind=r.kind,
                    cas_kt=cas,
                    entry_offset_nm=off,
                    turn_in_node=r.turn_in_node,
                    turn_in_leg=r.turn_in_leg,
                    turn_in_fraction=r.turn_in_fraction,
                    stretch_ident=r.stretch_ident,
                    stretch_kind=r.stretch_kind,
                )
                out.append((lever, r.nodes))
    return out


@dataclass
class _ChartBeamState:
    scheduled_ids: list[str]
    trajs: dict[str, Trajectory4D]
    levers: dict[str, ChartLever]
    cost: float
    f_score: float
    unscheduled: dict[str, int]


def _no_lever_reason(
    flight: ArrivalFlight,
    branches: list[ChartBranch],
    cfg: ChartSequencerConfig,
    n_levers: int,
    n_reached: int,
    rejections: list[str],
) -> str:
    if not branches:
        return f"{flight.flight_id}: chart has no branch for entry fix {flight.entry_fix}"
    offs = [entry_offset_nm(flight, b) for b in branches]
    if min(offs) > cfg.entry_capture_nm:
        return (
            f"{flight.flight_id}: entry is {min(offs):.1f} NM from the nearest charted IF "
            f"(entry_capture_nm={cfg.entry_capture_nm:.1f})"
        )
    first = f"; first rejection: {rejections[0]}" if rejections else ""
    return (
        f"{flight.flight_id}: no valid on-chart lever ({n_levers} simulated, "
        f"{n_reached} reached the gate{first})"
    )


def _compatible_chart_assignment(levers, flights, ranks, nom_times, env, cps, rwy_of=None):
    """Exact feasibility recovery over the finite set of verified chart levers.

    Pick the aircraft with the smallest remaining domain. A choice removes every
    incompatible option for each other flight. Pair checks are memoized. Only a
    complete assignment satisfying realized per-runway CPS is returned.
    """
    from functools import lru_cache

    multi_rwy = rwy_of is not None and len(set(rwy_of.values())) > 1

    @lru_cache(maxsize=None)
    def compatible(fid, i, other, j):
        tr, prev = levers[fid][i][1], levers[other][j][1]
        if env_same_runway(env, flights[fid].runway, flights[other].runway):
            lead, follow = (fid, other) if tr.faf_time_s < prev.faf_time_s else (other, fid)
            if abs(tr.faf_time_s-prev.faf_time_s) < env.time_sep(flights[lead].wake,flights[follow].wake)-FAF_SPACING_TOL_S:
                return False
        return check_trajectory_against_scheduled(
            tr, flights[fid].wake, [(prev, flights[other].wake)], env, require_on_chart=True)[0]

    def _cps_ok(tm):
        if not multi_rwy:
            order = sorted(tm, key=lambda fid: (tm[fid].faf_time_s, fid))
            return not any(abs(pos - ranks[fid]) > cps for pos, fid in enumerate(order, 1))
        by_rwy: dict[str, list[str]] = {}
        for fid in tm:
            by_rwy.setdefault(rwy_of[fid], []).append(fid)
        for fids in by_rwy.values():
            order = sorted(fids, key=lambda fid: (tm[fid].faf_time_s, fid))
            if any(abs(pos - ranks[fid]) > cps for pos, fid in enumerate(order, 1)):
                return False
        return True

    def search(chosen, domains):
        if not domains:
            tm = {fid: levers[fid][i][1] for fid,i in chosen.items()}
            if not _cps_ok(tm):
                return None
            order = sorted(tm, key=lambda fid:(tm[fid].faf_time_s,fid))
            lv = {fid: levers[fid][i][0] for fid,i in chosen.items()}
            return _ChartBeamState(order, tm, lv, 0, 0, {})
        fid = min(domains, key=lambda f:len(domains[f]))
        for i in domains[fid]:
            rest = {}
            for other, indices in domains.items():
                if fid == other:
                    continue
                rest[other] = [j for j in indices if compatible(fid,i,other,j)]
                if not rest[other]:
                    break
            else:
                result = search({**chosen,fid:i},rest)
                if result is not None:
                    return result
        return None

    domains = {fid: sorted(range(len(opts)), key=lambda i: flight_ops_cost(
        opts[i][1], nom_times[fid], env.cost_weights)) for fid,opts in levers.items()}
    return search({},domains)


def solve_wave_on_chart(
    wave: ArrivalWave,
    chart: ProcedureChart,
    env: TmaEnvironment,
    sim: StrangetideSimulator,
    *,
    config: ChartSequencerConfig | None = None,
) -> ChartWaveSolution:
    """Sequence ``wave`` strictly using on-chart levers (plus optional separate fallback)."""
    cfg = config or ChartSequencerConfig()
    if cfg.turn_in_mode not in _TURN_IN_MODES:
        raise ValueError(f"unknown turn_in_mode {cfg.turn_in_mode!r}; expected {_TURN_IN_MODES}")
    noms = sim.get_wave_nominals(wave)
    flights_by_id = {f.flight_id: f for f in wave.flights}
    rwy_of = {fid: env_runway_ident(env, f.runway) for fid, f in flights_by_id.items()}
    fcfs_ids = sorted(flights_by_id.keys(), key=lambda fid: (noms[fid].t_nom_s, fid))
    fcfs_rank: dict[str, int] = {}
    by_rwy_counts: dict[str, int] = {}
    for fid in fcfs_ids:
        r = rwy_of[fid]
        by_rwy_counts[r] = by_rwy_counts.get(r, 0) + 1
        fcfs_rank[fid] = by_rwy_counts[r]
    multi_rwy = len(by_rwy_counts) > 1
    nom_times = {fid: noms[fid].t_nom_s for fid in fcfs_ids}
    nom_fuel_cost = {
        fid: env.cost_weights.w_fuel * max(0.0, noms[fid].nominal_traj.fuel_kg)
        for fid in fcfs_ids
    }
    w_cross = env.cost_weights.w_cross
    cross_excl_nm = env.faf_gate.min_stabilized_nm + 0.5

    # Pre-simulate on-chart levers once per flight and keep only individually valid ones
    # (sim ok, FAF gate, keep-outs do not depend on other traffic).
    flight_levers: dict[str, list[tuple[ChartLever, Trajectory4D]]] = {}
    fail_reason: str | None = None
    total_sims = 0
    for fid in fcfs_ids:
        f = flights_by_id[fid]
        rwy = env_runway_spec(env, f.runway)
        brs = chart.branches_for(f.entry_fix, f.runway if env_is_multi_runway(env) else None)
        levers = chart_levers_for_flight(f, brs, cfg, runway=rwy)
        kept: list[tuple[ChartLever, Trajectory4D]] = []
        n_reached = 0
        rejections: list[str] = []
        if levers:
            specs = [(f, nodes, lv.cas_kt, wave.wind, 0, False) for lv, nodes in levers]
            trajs = sim.simulate_nodes_batch(specs)
            total_sims += len(specs)
            for (lv, _nodes), tr in zip(levers, trajs, strict=True):
                if not (tr.strangetide_feasible and tr.reached_gate):
                    continue
                n_reached += 1
                errs = check_faf_gate(tr, rwy.faf_gate, runway=rwy)
                errs += [f"keep-out {k}" for k in check_keep_outs(tr, env.keep_outs)]
                if errs:
                    rejections.append(f"{lv.branch_id}/{lv.kind}@{lv.cas_kt:.0f}kt {errs[0]}")
                    continue
                kept.append((lv, tr))
        flight_levers[fid] = kept
        if not kept and fail_reason is None:
            fail_reason = _no_lever_reason(f, brs, cfg, len(levers), n_reached, rejections)

    def _same_rwy_sep(sched_ids: list[str], trajs_map: dict[str, Trajectory4D], fid: str) -> float:
        r = rwy_of[fid]
        wake = flights_by_id[fid].wake
        return separation_time(
            (trajs_map[pid].faf_time_s, env.time_sep(flights_by_id[pid].wake, wake))
            for pid in sched_ids
            if rwy_of[pid] == r
        )

    def _eligible_for_state(state: _ChartBeamState, step: int) -> list[str]:
        if not multi_rwy:
            return cps_candidates(step, state.unscheduled, cfg.cps)
        best_rwy: tuple[float, str, list[str]] | None = None
        for r in sorted({rwy_of[fid] for fid in state.unscheduled}):
            step_r = 1 + sum(1 for pid in state.scheduled_ids if rwy_of[pid] == r)
            unsched_r = {fid: rank for fid, rank in state.unscheduled.items() if rwy_of[fid] == r}
            cands_r = cps_candidates(step_r, unsched_r, cfg.cps)
            if not cands_r:
                return []
            t_earliest = min(
                max(
                    _same_rwy_sep(state.scheduled_ids, state.trajs, fid),
                    nom_times[fid],
                )
                for fid in cands_r
            )
            key = (t_earliest, r, cands_r)
            if best_rwy is None or key[:2] < best_rwy[:2]:
                best_rwy = key
        return best_rwy[2] if best_rwy is not None else []

    def _heuristic(
        sched_ids: list[str], trajs_map: dict[str, Trajectory4D], unsched: dict[str, int]
    ) -> float | None:
        h = 0.0
        for uid in unsched:
            t_sep_u = _same_rwy_sep(sched_ids, trajs_map, uid)
            cands_u = flight_levers[uid]
            if t_sep_u - FAF_SPACING_TOL_S > max(tr.faf_time_s for _, tr in cands_u):
                return None
            forced_delay = max(0.0, t_sep_u - nom_times[uid])
            h += nom_fuel_cost[uid] + env.cost_weights.w_delay * forced_delay
        return h

    beam: list[_ChartBeamState] = []
    if fail_reason is None:
        beam = [_ChartBeamState([], {}, {}, 0.0, 0.0, dict(fcfs_rank))]
    for step in range(1, len(fcfs_ids) + 1):
        if not beam:
            break
        next_beam: list[_ChartBeamState] = []
        causes: list[str] = []
        for state in beam:
            eligible = _eligible_for_state(state, step)
            if not eligible:
                causes.append(f"CPS constraint leaves no eligible flight (cps={cfg.cps})")
                continue
            sched_pairs = [
                (state.trajs[pid], flights_by_id[pid].wake) for pid in state.scheduled_ids
            ]
            sched_trajs = [state.trajs[pid] for pid in state.scheduled_ids]
            for fid in eligible:
                flight = flights_by_id[fid]
                t_sep = _same_rwy_sep(state.scheduled_ids, state.trajs, fid)
                cands = flight_levers[fid]
                t_min = min(tr.faf_time_s for _, tr in cands)
                t_max = max(tr.faf_time_s for _, tr in cands)
                if target_slot(t_sep - FAF_SPACING_TOL_S, t_min, t_max) is None:
                    causes.append(
                        f"{fid}: separation-legal FAF time {t_sep:.0f}s is after the latest "
                        f"on-chart arrival {t_max:.0f}s"
                    )
                    continue

                best: tuple[ChartLever, Trajectory4D, float] | None = None
                last_conflict = ""
                for lv, tr in cands:
                    # lands after every placed same-runway leader: placement order == FAF order
                    if tr.faf_time_s < t_sep - FAF_SPACING_TOL_S:
                        continue
                    ok, why = check_trajectory_against_scheduled(
                        tr, flight.wake, sched_pairs, env, require_on_chart=True
                    )
                    if not ok:
                        last_conflict = why[0] if why else "conflict"
                        continue
                    n_cross = 0
                    if w_cross > 0.0 and sched_trajs:
                        n_cross = count_crossings_against(
                            tr,
                            sched_trajs,
                            vertical_thresh_ft=env.vertical_sep_ft,
                            exclude_final_nm=cross_excl_nm,
                            env=env,
                        )
                    fc = flight_ops_cost(tr, nom_times[fid], env.cost_weights, n_cross)
                    if best is None or fc < best[2]:
                        best = (lv, tr, fc)

                if best is None:
                    causes.append(
                        f"{fid}: no lever fits after {t_sep:.0f}s"
                        + (f" ({last_conflict})" if last_conflict else "")
                    )
                    continue
                lv, tr, fc = best
                new_unsched = dict(state.unscheduled)
                del new_unsched[fid]
                new_trajs = dict(state.trajs)
                new_trajs[fid] = tr
                new_sched = [*state.scheduled_ids, fid]
                h_rem = _heuristic(new_sched, new_trajs, new_unsched)
                if h_rem is None:
                    causes.append(f"{fid}: placing it leaves a later flight without a legal slot")
                    continue
                new_lvs = dict(state.levers)
                new_lvs[fid] = lv
                new_g = state.cost + fc
                next_beam.append(
                    _ChartBeamState(
                        new_sched, new_trajs, new_lvs, new_g, new_g + h_rem, new_unsched
                    )
                )

        if not next_beam:
            beam = []
            if fail_reason is None:
                fail_reason = f"beam emptied at step {step}/{len(fcfs_ids)}: " + (
                    causes[0] if causes else "no candidate"
                )
            break
        next_beam.sort(key=lambda s: s.f_score)
        beam = next_beam[: cfg.beam_width]

    if not beam and flight_levers and all(flight_levers.values()):
        recovered = _compatible_chart_assignment(
            flight_levers, flights_by_id, fcfs_rank, nom_times, env, cfg.cps, rwy_of=rwy_of
        )
        if recovered is not None:
            beam = [recovered]
        elif fail_reason:
            fail_reason += "; no compatible assignment among the verified chart levers"
    if beam:
        best_s = beam[0]
        rep = check_wave_feasibility(wave, best_s.trajs, env, require_on_chart=True)
        drho = wave_occupancy(best_s.trajs, env.grid)
        j_ops = wave_ops_cost(best_s.trajs, nom_times, env) if rep.feasible else math.inf
        realized = tuple(sorted(best_s.trajs, key=lambda i: (best_s.trajs[i].faf_time_s, i)))
        return ChartWaveSolution(
            wave_id=wave.wave_id,
            chart_name=chart.name,
            turn_in_mode=cfg.turn_in_mode,
            chart_only_feasible=rep.feasible,
            feasible_with_fallback=rep.feasible,
            n_off_chart_interventions=0,
            trajectories=best_s.trajs,
            assigned_branches={fid: lv.branch_id for fid, lv in best_s.levers.items()},
            feasibility=rep,
            j_ops=j_ops,
            drho=drho,
            sequence_order=realized,
            n_sim_calls=total_sims,
            assigned_levers=dict(best_s.levers),
        )

    # Chart-only failed -> optionally run off-chart fallback (always reported separately!)
    if cfg.allow_off_chart_fallback:
        fb = solve_wave(
            wave,
            env,
            sim,
            config=SequencerConfig(beam_width=cfg.beam_width, cps=cfg.cps, seed=cfg.seed),
        )
        total_sims += fb.n_sim_calls
        if fb.feasible:
            marked = {
                fid: dataclasses.replace(tr, off_chart=True) for fid, tr in fb.trajectories.items()
            }
            rep = check_wave_feasibility(wave, marked, env, require_on_chart=False)
            return ChartWaveSolution(
                wave_id=wave.wave_id,
                chart_name=chart.name,
                turn_in_mode=cfg.turn_in_mode,
                chart_only_feasible=False,
                feasible_with_fallback=rep.feasible,
                n_off_chart_interventions=len(marked),
                trajectories=marked,
                assigned_branches={fid: "OFF_CHART" for fid in marked},
                feasibility=rep,
                j_ops=fb.j_ops,
                drho=fb.drho,
                sequence_order=fb.sequence_order,
                n_sim_calls=total_sims,
                assigned_levers={},
            )

    empty_rep = check_wave_feasibility(wave, {}, env, require_on_chart=True)
    cause = fail_reason or "chart-only sequencing found no solution"
    empty_rep = dataclasses.replace(empty_rep, reasons=(cause, *empty_rep.reasons))
    return ChartWaveSolution(
        wave_id=wave.wave_id,
        chart_name=chart.name,
        turn_in_mode=cfg.turn_in_mode,
        chart_only_feasible=False,
        feasible_with_fallback=False,
        n_off_chart_interventions=0,
        trajectories={},
        assigned_branches={},
        feasibility=empty_rep,
        j_ops=math.inf,
        drho=env.grid.zeros(),
        sequence_order=(),
        n_sim_calls=total_sims,
        assigned_levers={},
    )


HAND_BYPASS_OFFSET_NM = 8.0  # lateral offset of the upstream-feeder bypass dogleg fix
HAND_BYPASS_MAX_OFFSET_FRAC = 0.3  # of the IF -> intercept chord; keeps the dogleg turn <= ~62 deg


def _bypass_dogleg_fix(
    x0: float, y0: float, x1: float, y1: float, *, toward_faf: bool = False,
    initial_course: float | None = None, radius_nm: float = 0.0
) -> tuple[float, float]:
    """Dogleg fix of the hand chart's upstream bypass (path stretch ahead of the entry).

    The fix sits at the midpoint of the chord from the IF ``(x0, y0)`` to the intercept fix
    ``(x1, y1)``, offset perpendicular to the chord on the side away from the FAF (origin),
    or on the FAF side with ``toward_faf``. It is always ahead of the IF, so the first leg
    never points back out of the TMA.
    """
    lx, ly = x1 - x0, y1 - y0
    length = math.hypot(lx, ly)
    cx, cy = 0.5 * (x0 + x1), 0.5 * (y0 + y1)
    if length < 1e-9:
        return cx, cy
    nx, ny = -ly / length, lx / length
    away = nx * cx + ny * cy
    if away < -1e-9 or (abs(away) <= 1e-9 and nx > 0.0):
        nx, ny = -nx, -ny
    if toward_faf:
        nx, ny = -nx, -ny
    d = min(HAND_BYPASS_OFFSET_NM, HAND_BYPASS_MAX_OFFSET_FRAC * length)
    if initial_course is not None:
        # Allow the first banked heading change its tangent lead distance before
        # placing the bypass midpoint. The chart's original offset is preserved.
        course = math.atan2(cy + d * ny - y0, cx + d * nx - x0)
        delta = math.remainder(course - initial_course, math.tau)
        lead = min(length / 2, radius_nm * math.tan(abs(delta) / 2))
        cx += lead * lx / length
        cy += lead * ly / length
    return cx + d * nx, cy + d * ny


def build_hand_designed_merge_chart(
    waves: list[ArrivalWave],
    env: TmaEnvironment,
    *,
    name: str = "hand_designed_merge",
) -> ProcedureChart:
    """Reference human baseline: merge chart with nominal + trombone bypass per stream/runway."""
    # Compute median entry coordinates per (entry_fix, runway) stream from the waves
    by_fix: dict[tuple[str, str], list[tuple[float, float]]] = {}
    for w in waves:
        for f in w.flights:
            rwy_id = f.runway if env_is_multi_runway(env) else ""
            by_fix.setdefault((f.entry_fix, rwy_id), []).append((f.entry_x_nm, f.entry_y_nm))

    branches: list[ChartBranch] = []
    for (fix, rwy_id), pts in sorted(by_fix.items()):
        rwy = env_runway_spec(env, rwy_id)
        skey = env_stream_key(env, fix, rwy_id)
        s_fin = max(6.0, rwy.faf_gate.min_stabilized_nm + 1.0)
        lpts = [rwy.to_local(x, y) for x, y in pts]
        mx = float(np.median([p[0] for p in lpts]))
        my = float(np.median([p[1] for p in lpts]))
        side = 1.0 if my >= 0.0 else -1.0

        def _gnode(lx: float, ly: float, kind: str = "TF", ident: str = "") -> WaypointNode:
            gx, gy = rwy.to_global(lx, ly)
            return WaypointNode(gx, gy, kind=kind, ident=ident)

        # Nominal feeder -> shared 30-deg intercept -> stabilized final
        if mx > -s_fin:
            # Downwind stream (e.g. SW): downwind -> base -> 30-deg intercept -> final
            nom_nodes = (
                _gnode(mx, my, kind="IF", ident=f"{skey}0"),
                _gnode(-s_fin - 10.0, side * 14.0, kind="TF", ident=f"{skey}DW"),
                _gnode(-s_fin - 4.5, side * 2.5, kind="TF", ident=f"{skey}IN"),
                _gnode(-s_fin, 0.0, kind="TF", ident="JOIN"),
                _gnode(0.0, 0.0, kind="TF", ident="FAF"),
            )
            ext_nodes = (
                _gnode(mx, my, kind="IF", ident=f"{skey}E0"),
                _gnode(-s_fin - 18.0, side * 17.0, kind="TF", ident=f"{skey}EDW"),
                _gnode(-s_fin - 10.5, side * 2.5, kind="TF", ident=f"{skey}EIN"),
                _gnode(-s_fin - 6.0, 0.0, kind="TF", ident="JOIN"),
                _gnode(0.0, 0.0, kind="TF", ident="FAF"),
            )
        else:
            # Direct upstream feeder (e.g. NW): direct 30-deg merge + 1 standardized bypass
            # (a dogleg ahead of the entry that joins the final 6 NM further out).
            nom_nodes = (
                _gnode(mx, my, kind="IF", ident=f"{skey}0"),
                _gnode(-s_fin - 4.5, side * 2.5, kind="TF", ident=f"{skey}IN"),
                _gnode(-s_fin, 0.0, kind="TF", ident="JOIN"),
                _gnode(0.0, 0.0, kind="TF", ident="FAF"),
            )
            ein_x, ein_y = -s_fin - 10.5, side * 2.5
            ext_nodes = ()
            # Offset away from the FAF unless that side enters a keep-out and the other does not.
            radius = max(
                min_turn_radius_nm(f.entry_cas_kt, f.entry_alt_ft)
                for w in waves
                for f in w.flights
                if f.entry_fix == fix and (not rwy_id or f.runway == rwy_id)
            )
            origin = WaypointNode(mx, my, "IF")
            first = tangent_final(mx, my, rwy.faf_gate.min_stabilized_nm, radius)[0]
            entry_course = leg_heading(origin, first)
            for toward_faf in (False, True):
                d1_x, d1_y = _bypass_dogleg_fix(mx, my, ein_x, ein_y, toward_faf=toward_faf,
                                                initial_course=entry_course, radius_nm=radius)
                cand = (
                    _gnode(mx, my, kind="IF", ident=f"{skey}E0"),
                    _gnode(d1_x, d1_y, kind="TF", ident=f"{skey}D1"),
                    _gnode(ein_x, ein_y, kind="TF", ident=f"{skey}EIN"),
                    _gnode(-s_fin - 6.0, 0.0, kind="TF", ident="JOIN"),
                    _gnode(0.0, 0.0, kind="TF", ident="FAF"),
                )
                ext_nodes = ext_nodes or cand
                probe = ChartBranch(branch_id=f"{skey}_EXT", entry_fix=fix, nodes=cand, runway=rwy_id)
                if not any(v.kind == "keep_out" for v in validate_branch(probe, env)):
                    ext_nodes = cand
                    break
        branches.append(ChartBranch(branch_id=f"{skey}_NOM", entry_fix=fix, nodes=nom_nodes, runway=rwy_id))
        branches.append(ChartBranch(branch_id=f"{skey}_EXT", entry_fix=fix, nodes=ext_nodes, runway=rwy_id))

    chart = ProcedureChart(name=name, branches=tuple(branches))
    # Same geometry validator as extracted charts, so both are reported on equal terms.
    found = validate_chart(chart, env)
    msgs = tuple(f"{v.kind}: {v.branch_id}: {v.detail}" for v in found)
    return dataclasses.replace(chart, validation=msgs)
