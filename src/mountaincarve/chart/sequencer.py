"""Chart-bound inner sequencer (on-chart levers only) and hand-designed baseline (plan §4.2, §6 M1).

Explicitly distinguishes:
- ``turn_in_node``: transitions/turn-ins permitted only at discrete charted waypoints.
- ``turn_in_distance``: aircraft may turn in continuously at along-track distance
  ``s_turn`` along a charted sequencing leg toward the merge/final.

Reports complete chart-only waves, incomplete chart-only waves, and any optional
off-chart tactical interventions separately (plan §3.2, §4.2).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Literal

import numpy as np
from numpy.typing import NDArray

from mountaincarve.chart.extract import ChartBranch, ProcedureChart
from mountaincarve.env import (
    ArrivalFlight,
    ArrivalWave,
    FeasibilityReport,
    TmaEnvironment,
    Trajectory4D,
    check_trajectory_against_scheduled,
    check_wave_feasibility,
    flight_ops_cost,
    wave_occupancy,
    wave_ops_cost,
)
from mountaincarve.inner.cps import cps_candidates, separation_time, target_slot
from mountaincarve.inner.sequencer import SequencerConfig, solve_wave
from mountaincarve.inner.simulator import StrangetideSimulator, WaypointNode

TurnInMode = Literal["turn_in_node", "turn_in_distance"]

CHART_CAS_OPTIONS_KT: tuple[float, ...] = (200.0, 220.0, 240.0, 260.0, 280.0)


@dataclass(frozen=True)
class ChartSequencerConfig:
    """Configuration for the Phase 2 chart-bound sequencer."""

    turn_in_mode: TurnInMode = "turn_in_node"
    beam_width: int = 3
    cps: int = 2
    allow_off_chart_fallback: bool = False
    seed: int = 0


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
    sequence_order: tuple[str, ...]
    n_sim_calls: int = 0


def _adapt_branch_to_flight(
    flight: ArrivalFlight,
    branch: ChartBranch,
    *,
    turn_in_frac: float | None = None,
) -> tuple[WaypointNode, ...]:
    """Attach a flight's actual entry point to a charted branch.

    If ``turn_in_frac`` is provided (``turn_in_distance`` mode, in ``(0, 1]``),
    the aircraft flies along the charted upstream legs up to fraction
    ``turn_in_frac`` of the sequencing leg before turning directly to ``JOIN -> FAF``.
    """
    nodes = list(branch.nodes)
    # Replace initial fix with flight's actual entry position, keeping charted interior fixes
    entry = WaypointNode(flight.entry_x_nm, flight.entry_y_nm, kind="IF", ident="ENTRY")
    if len(nodes) <= 2:
        return (entry, *nodes[1:])

    # Find JOIN index (second-to-last node)
    join_idx = len(nodes) - 2
    upstream = nodes[1:join_idx]
    tail = nodes[join_idx:]  # [JOIN, FAF]

    if turn_in_frac is None or not upstream:
        return (entry, *upstream, *tail)

    # Continuous tactical turn-in along the charted upstream polyline
    pts = np.array([[entry.x_nm, entry.y_nm]] + [[n.x_nm, n.y_nm] for n in upstream], dtype=float)
    seg = np.diff(pts, axis=0)
    lens = np.hypot(seg[:, 0], seg[:, 1])
    total = float(np.sum(lens))
    if total < 2.0:
        return (entry, *upstream, *tail)
    target_s = float(np.clip(turn_in_frac, 0.25, 1.0)) * total

    out_nodes: list[WaypointNode] = [entry]
    acc = 0.0
    for idx_seg, seg_len in enumerate(lens):
        if acc + seg_len >= target_s:
            rem = max(0.0, target_s - acc)
            f = rem / max(seg_len, 1e-6)
            tx = float(pts[idx_seg, 0] + f * (pts[idx_seg + 1, 0] - pts[idx_seg, 0]))
            ty = float(pts[idx_seg, 1] + f * (pts[idx_seg + 1, 1] - pts[idx_seg, 1]))
            if math.hypot(tx - out_nodes[-1].x_nm, ty - out_nodes[-1].y_nm) >= 1.5:
                out_nodes.append(WaypointNode(tx, ty, kind="TF", ident="TURNIN"))
            break
        acc += seg_len
        out_nodes.append(upstream[idx_seg])
    return tuple(out_nodes + tail)


def _branch_candidates_for_flight(
    flight: ArrivalFlight,
    branches: list[ChartBranch],
    turn_in_mode: TurnInMode,
) -> list[tuple[str, tuple[WaypointNode, ...], float]]:
    """Enumerate on-chart ``(branch_id, nodes, cas_kt)`` levers."""
    out: list[tuple[str, tuple[WaypointNode, ...], float]] = []
    fracs: tuple[float | None, ...] = (
        (None,) if turn_in_mode == "turn_in_node" else (0.45, 0.65, 0.82, 1.0)
    )
    for br in branches:
        for frac in fracs:
            nodes = _adapt_branch_to_flight(flight, br, turn_in_frac=frac)
            for cas in CHART_CAS_OPTIONS_KT:
                out.append((br.branch_id, nodes, cas))
    return out


@dataclass
class _ChartBeamState:
    scheduled_ids: list[str]
    trajs: dict[str, Trajectory4D]
    branches: dict[str, str]
    cost: float
    f_score: float
    unscheduled: dict[str, int]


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
    noms = sim.get_wave_nominals(wave)
    flights_by_id = {f.flight_id: f for f in wave.flights}
    fcfs_ids = sorted(flights_by_id.keys(), key=lambda fid: (noms[fid].t_nom_s, fid))
    fcfs_rank = {fid: idx + 1 for idx, fid in enumerate(fcfs_ids)}
    nom_times = {fid: noms[fid].t_nom_s for fid in fcfs_ids}
    nom_fuel_cost = {
        fid: env.cost_weights.w_fuel * max(0.0, noms[fid].nominal_traj.fuel_kg)
        for fid in fcfs_ids
    }

    # Pre-simulate all on-chart lever trajectories per flight once (fast batched C++!)
    flight_lever_trajs: dict[str, list[tuple[str, Trajectory4D]]] = {}
    total_sims = 0
    for f in wave.flights:
        brs = chart.branches_for(f.entry_fix)
        if not brs:
            flight_lever_trajs[f.flight_id] = []
            continue
        levers = _branch_candidates_for_flight(f, brs, cfg.turn_in_mode)
        specs = [(f, nodes, cas, wave.wind, 0, False) for _bid, nodes, cas in levers]
        trajs = sim.simulate_nodes_batch(specs)
        total_sims += len(specs)
        flight_lever_trajs[f.flight_id] = [
            (levers[i][0], trajs[i])
            for i in range(len(levers))
            if trajs[i].strangetide_feasible and trajs[i].reached_gate
        ]

    def _heuristic(
        sched_ids: list[str], trajs_map: dict[str, Trajectory4D], unsched: dict[str, int]
    ) -> float | None:
        h = 0.0
        for uid in unsched:
            uf = flights_by_id[uid]
            t_sep_u = separation_time(
                (trajs_map[pid].faf_time_s, env.time_sep(flights_by_id[pid].wake, uf.wake))
                for pid in sched_ids
            )
            cands_u = flight_lever_trajs[uid]
            if not cands_u or t_sep_u > max(tr.faf_time_s for _, tr in cands_u) + 1.0:
                return None
            forced_delay = max(0.0, t_sep_u - nom_times[uid])
            h += nom_fuel_cost[uid] + env.cost_weights.w_delay * forced_delay
        return h

    beam: list[_ChartBeamState] = [
        _ChartBeamState([], {}, {}, 0.0, 0.0, dict(fcfs_rank))
    ]
    for step in range(1, len(fcfs_ids) + 1):
        next_beam: list[_ChartBeamState] = []
        for state in beam:
            eligible = cps_candidates(step, state.unscheduled, cfg.cps)
            if not eligible:
                continue
            sched_pairs = [
                (state.trajs[pid], flights_by_id[pid].wake) for pid in state.scheduled_ids
            ]
            for fid in eligible:
                flight = flights_by_id[fid]
                leaders = [
                    (state.trajs[pid].faf_time_s, env.time_sep(flights_by_id[pid].wake, flight.wake))
                    for pid in state.scheduled_ids
                ]
                t_sep = separation_time(leaders)
                cands = flight_lever_trajs[fid]
                if not cands:
                    continue
                t_min = min(tr.faf_time_s for _, tr in cands)
                t_max = max(tr.faf_time_s for _, tr in cands)
                if target_slot(t_sep, t_min, t_max) is None:
                    continue

                best: tuple[str, Trajectory4D, float] | None = None
                for bid, tr in cands:
                    if tr.faf_time_s < t_sep - 1.0:
                        continue
                    ok, _ = check_trajectory_against_scheduled(
                        tr, flight.wake, sched_pairs, env, require_on_chart=True
                    )
                    if not ok:
                        continue
                    fc = flight_ops_cost(tr, nom_times[fid], env.cost_weights)
                    if best is None or fc < best[2]:
                        best = (bid, tr, fc)

                if best is None:
                    continue
                bid, tr, fc = best
                new_unsched = dict(state.unscheduled)
                del new_unsched[fid]
                new_trajs = dict(state.trajs)
                new_trajs[fid] = tr
                new_sched = [*state.scheduled_ids, fid]
                h_rem = _heuristic(new_sched, new_trajs, new_unsched)
                if h_rem is None:
                    continue
                new_brs = dict(state.branches)
                new_brs[fid] = bid
                new_g = state.cost + fc
                next_beam.append(
                    _ChartBeamState(new_sched, new_trajs, new_brs, new_g, new_g + h_rem, new_unsched)
                )

        if not next_beam:
            beam = []
            break
        next_beam.sort(key=lambda s: s.f_score)
        beam = next_beam[: cfg.beam_width]

    if beam:
        best_s = beam[0]
        rep = check_wave_feasibility(wave, best_s.trajs, env, require_on_chart=True)
        drho = wave_occupancy(best_s.trajs, env.grid)
        j_ops = wave_ops_cost(best_s.trajs, nom_times, env) if rep.feasible else math.inf
        return ChartWaveSolution(
            wave_id=wave.wave_id,
            chart_name=chart.name,
            turn_in_mode=cfg.turn_in_mode,
            chart_only_feasible=rep.feasible,
            feasible_with_fallback=rep.feasible,
            n_off_chart_interventions=0,
            trajectories=best_s.trajs,
            assigned_branches=best_s.branches,
            feasibility=rep,
            j_ops=j_ops,
            drho=drho,
            sequence_order=tuple(best_s.scheduled_ids),
            n_sim_calls=total_sims,
        )

    # Chart-only failed -> optionally run off-chart fallback (always reported separately!)
    if cfg.allow_off_chart_fallback:
        fb = solve_wave(wave, env, sim, config=SequencerConfig(beam_width=cfg.beam_width, cps=cfg.cps, seed=cfg.seed))
        total_sims += fb.n_sim_calls
        if fb.feasible:
            marked = {
                fid: Trajectory4D(
                    flight_id=tr.flight_id,
                    t_s=tr.t_s,
                    xyz=tr.xyz,
                    cas_kt=tr.cas_kt,
                    fuel_kg=tr.fuel_kg,
                    faf_time_s=tr.faf_time_s,
                    n_tokens=tr.n_tokens,
                    strangetide_feasible=tr.strangetide_feasible,
                    reached_gate=tr.reached_gate,
                    all_met=tr.all_met,
                    status_detail=tr.status_detail,
                    off_chart=True,
                )
                for fid, tr in fb.trajectories.items()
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
            )

    empty_rep = check_wave_feasibility(wave, {}, env, require_on_chart=True)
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
    )


def build_hand_designed_merge_chart(
    waves: list[ArrivalWave],
    env: TmaEnvironment,
    *,
    name: str = "hand_designed_merge",
) -> ProcedureChart:
    """Reference human baseline: simple two-stream merge with nominal + trombone bypass (plan §6 M1)."""
    # Compute median entry coordinates per stream from the waves
    by_fix: dict[str, list[tuple[float, float]]] = {}
    for w in waves:
        for f in w.flights:
            by_fix.setdefault(f.entry_fix, []).append((f.entry_x_nm, f.entry_y_nm))

    s_fin = max(6.0, env.faf_gate.min_stabilized_nm + 1.0)
    branches: list[ChartBranch] = []
    for fix, pts in sorted(by_fix.items()):
        mx = float(np.median([p[0] for p in pts]))
        my = float(np.median([p[1] for p in pts]))
        side = 1.0 if my >= 0.0 else -1.0

        # Nominal feeder -> shared 30-deg intercept -> stabilized final
        if mx > -s_fin:
            # Downwind stream (e.g. SW): downwind -> base -> 30-deg intercept -> final
            nom_nodes = (
                WaypointNode(mx, my, kind="IF", ident=f"{fix}0"),
                WaypointNode(-s_fin - 10.0, side * 14.0, kind="TF", ident=f"{fix}DW"),
                WaypointNode(-s_fin - 4.5, side * 2.5, kind="TF", ident=f"{fix}IN"),
                WaypointNode(-s_fin, 0.0, kind="TF", ident="JOIN"),
                WaypointNode(0.0, 0.0, kind="TF", ident="FAF"),
            )
            ext_nodes = (
                WaypointNode(mx, my, kind="IF", ident=f"{fix}E0"),
                WaypointNode(-s_fin - 18.0, side * 17.0, kind="TF", ident=f"{fix}EDW"),
                WaypointNode(-s_fin - 10.5, side * 2.5, kind="TF", ident=f"{fix}EIN"),
                WaypointNode(-s_fin - 6.0, 0.0, kind="TF", ident="JOIN"),
                WaypointNode(0.0, 0.0, kind="TF", ident="FAF"),
            )
        else:
            # Direct upstream feeder (e.g. NW): direct 30-deg merge + 1 standardized bypass
            nom_nodes = (
                WaypointNode(mx, my, kind="IF", ident=f"{fix}0"),
                WaypointNode(-s_fin - 4.5, side * 2.5, kind="TF", ident=f"{fix}IN"),
                WaypointNode(-s_fin, 0.0, kind="TF", ident="JOIN"),
                WaypointNode(0.0, 0.0, kind="TF", ident="FAF"),
            )
            ext_nodes = (
                WaypointNode(mx, my, kind="IF", ident=f"{fix}E0"),
                WaypointNode(mx - 5.0, my + side * 6.0, kind="TF", ident=f"{fix}D1"),
                WaypointNode(-s_fin - 10.5, side * 2.5, kind="TF", ident=f"{fix}EIN"),
                WaypointNode(-s_fin - 6.0, 0.0, kind="TF", ident="JOIN"),
                WaypointNode(0.0, 0.0, kind="TF", ident="FAF"),
            )
        branches.append(ChartBranch(branch_id=f"{fix}_NOM", entry_fix=fix, nodes=nom_nodes))
        branches.append(ChartBranch(branch_id=f"{fix}_EXT", entry_fix=fix, nodes=ext_nodes))

    return ProcedureChart(name=name, branches=tuple(branches))
