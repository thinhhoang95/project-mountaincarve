"""Priority-ordered CPS beam sequencer with 2-stage evaluation, widening, and 1-opt (plan §3.3)."""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
from numpy.typing import NDArray

from mountaincarve.env import (
    ArrivalFlight,
    ArrivalWave,
    FeasibilityReport,
    TmaEnvironment,
    Trajectory4D,
    WakeClass,
    check_trajectory_against_scheduled,
    check_wave_feasibility,
    flight_ops_cost,
    wave_occupancy,
    wave_ops_cost,
)
from mountaincarve.inner.candidates import MotifLookup, generate_candidates
from mountaincarve.inner.cps import cps_candidates, separation_time, target_slot
from mountaincarve.inner.grammar import EditChain
from mountaincarve.inner.prescreen import prescreen_candidates
from mountaincarve.inner.simulator import NominalFlightInfo, StrangetideSimulator
from mountaincarve.penalty import surrogate_cost


@dataclass(frozen=True)
class WideningEvent:
    """Logged widening or terminal failure event during Stage 2 verification (plan §3.3)."""

    wave_id: str
    flight_id: str
    tier: int  # 1 = full Stage-1 survivors, 2 = relaxed tol + expanded batch, 3 = terminal failure
    recovered: bool
    reason: str


@dataclass(frozen=True)
class SequencerConfig:
    """Inner-loop sequencer hyperparameters."""

    beam_width: int = 3
    cps: int = 2
    n_candidates: int = 36
    top_k: int = 6
    eta_tol_s: float = 25.0
    widened_eta_tol_s: float = 120.0
    run_1opt: bool = True
    n_1opt_flights: int = 2
    disable_prescreen: bool = False  # True for full-candidate calibration
    seed: int = 0


@dataclass(frozen=True)
class WaveSolution:
    """Result of solving one arrival wave."""

    wave_id: str
    feasible: bool
    trajectories: dict[str, Trajectory4D]
    chains: dict[str, EditChain]
    feasibility: FeasibilityReport
    j_ops: float
    drho: NDArray[np.float64]
    surrogate: float
    sequence_order: tuple[str, ...]
    widening_events: tuple[WideningEvent, ...] = ()
    n_sim_calls: int = 0


@dataclass
class _BeamState:
    scheduled_ids: list[str]
    trajs: dict[str, Trajectory4D]
    chains: dict[str, EditChain]
    cost: float
    f_score: float  # g(state) + admissible heuristic h(state) for fair cross-subset beam ranking
    drho: NDArray[np.float64]
    unscheduled: dict[str, int]  # flight_id -> FCFS rank (1-based)


def _evaluate_flight_candidates(
    wave_id: str,
    flight: ArrivalFlight,
    nom_info: NominalFlightInfo,
    t_slot_s: float,
    scheduled: list[tuple[Trajectory4D, WakeClass]],
    wind,
    env: TmaEnvironment,
    sim: StrangetideSimulator,
    weights: NDArray[np.float64] | None,
    motif_archive: MotifLookup | None,
    cfg: SequencerConfig,
    rng: np.random.Generator,
    widening_log: list[WideningEvent],
    *,
    extra_chains: list[EditChain] | None = None,
) -> tuple[tuple[Trajectory4D, EditChain, float, NDArray[np.float64]] | None, int]:
    """2-stage candidate evaluation with tiered widening on failure (plan §3.3 step 3)."""
    dt_req = max(0.0, t_slot_s - nom_info.t_nom_s)
    chains = generate_candidates(
        flight,
        dt_req,
        motif_archive=motif_archive,
        rng=rng,
        n_candidates=cfg.n_candidates,
        expanded=False,
    )
    if extra_chains:
        seen = set(chains)
        for ch in extra_chains:
            if ch not in seen:
                chains.insert(0, ch)
                seen.add(ch)

    has_w = weights is not None and bool(np.any(weights > 0.0))
    n_sims = 0

    def pick_best(
        cand_chains: list[EditChain],
    ) -> tuple[Trajectory4D, EditChain, float, NDArray[np.float64]] | None:
        nonlocal n_sims
        if not cand_chains:
            return None
        trajs = sim.simulate_chains_batch(flight, cand_chains, wind)
        n_sims += len(cand_chains)
        best: tuple[Trajectory4D, EditChain, float, NDArray[np.float64]] | None = None
        for ch, tr in zip(cand_chains, trajs, strict=True):
            ok, _ = check_trajectory_against_scheduled(tr, flight.wake, scheduled, env)
            if not ok:
                continue
            dr = env.grid.occupancy(tr.xyz)
            f_cost = flight_ops_cost(tr, nom_info.t_nom_s, env.cost_weights)
            if has_w and weights is not None:
                f_cost += float(np.vdot(weights, dr))
            if best is None or f_cost < best[2]:
                best = (tr, ch, f_cost, dr)
        return best

    if cfg.disable_prescreen:
        res = pick_best(chains)
        if res is None:
            widening_log.append(
                WideningEvent(wave_id, flight.flight_id, tier=3, recovered=False, reason="all candidates failed (prescreen disabled)")
            )
        return res, n_sims

    # Stage 1 pre-screen
    survivors, rejected = prescreen_candidates(
        flight,
        chains,
        nom_info,
        t_slot_s,
        env,
        weights,
        eta_tol_s=cfg.eta_tol_s,
        allow_earlier_than_slot=(len(scheduled) == 0),
    )

    # Stage 2: Top-K survivors
    top_chains = [r.chain for r in survivors[: cfg.top_k]]
    best = pick_best(top_chains)
    if best is not None:
        return best, n_sims

    # Tier 1 widening: remaining Stage 1 survivors
    rem_chains = [r.chain for r in survivors[cfg.top_k :]]
    if rem_chains:
        best = pick_best(rem_chains)
        if best is not None:
            widening_log.append(
                WideningEvent(wave_id, flight.flight_id, tier=1, recovered=True, reason="recovered in remaining Stage-1 survivors")
            )
            return best, n_sims

    # Tier 2 widening: relax ETA tolerance and sample expanded exploratory batch
    expanded_chains = generate_candidates(
        flight,
        dt_req,
        motif_archive=motif_archive,
        rng=rng,
        n_candidates=max(cfg.n_candidates, 48),
        expanded=True,
    )
    already_tested = set(top_chains) | set(rem_chains)
    fresh_exp = [c for c in expanded_chains if c not in already_tested]
    # Also include previously rejected Stage 1 chains (without keep-out hit)
    for r in rejected:
        if not r.keepout_hit and r.chain not in already_tested:
            fresh_exp.append(r.chain)
            already_tested.add(r.chain)

    exp_surv, _ = prescreen_candidates(
        flight,
        fresh_exp,
        nom_info,
        t_slot_s,
        env,
        weights,
        eta_tol_s=cfg.widened_eta_tol_s,
        allow_earlier_than_slot=(len(scheduled) == 0),
    )
    best = pick_best([r.chain for r in exp_surv[: max(16, cfg.top_k * 3)]])
    if best is not None:
        widening_log.append(
            WideningEvent(wave_id, flight.flight_id, tier=2, recovered=True, reason="recovered in Tier-2 relaxed+expanded batch")
        )
        return best, n_sims

    widening_log.append(
        WideningEvent(
            wave_id,
            flight.flight_id,
            tier=3,
            recovered=False,
            reason=f"terminal failure after Tier-2 widening (dt_req={dt_req:.1f}s)",
        )
    )
    return None, n_sims


def solve_wave(
    wave: ArrivalWave,
    env: TmaEnvironment,
    sim: StrangetideSimulator,
    weights: NDArray[np.float64] | None = None,
    *,
    motif_archive: MotifLookup | None = None,
    config: SequencerConfig | None = None,
    incumbent_chains: dict[str, EditChain] | None = None,
) -> WaveSolution:
    """Solve a single arrival wave using CPS beam search + 1-opt refinement (plan §3.3)."""
    cfg = config or SequencerConfig()
    rng = np.random.default_rng(cfg.seed)
    noms = sim.get_wave_nominals(wave)
    flights_by_id = {f.flight_id: f for f in wave.flights}

    # FCFS order by nominal FAF ETA (1-based ranks)
    fcfs_ids = sorted(flights_by_id.keys(), key=lambda fid: (noms[fid].t_nom_s, fid))
    fcfs_rank = {fid: idx + 1 for idx, fid in enumerate(fcfs_ids)}
    nom_times = {fid: noms[fid].t_nom_s for fid in fcfs_ids}

    w_arr = weights if weights is not None else env.grid.zeros()
    widening_log: list[WideningEvent] = []
    total_sims = 0

    beam: list[_BeamState] = [
        _BeamState(
            scheduled_ids=[],
            trajs={},
            chains={},
            cost=0.0,
            f_score=0.0,
            drho=env.grid.zeros(),
            unscheduled=dict(fcfs_rank),
        )
    ]

    nom_fuel_cost = {
        fid: env.cost_weights.w_fuel * max(0.0, noms[fid].nominal_traj.fuel_kg)
        for fid in fcfs_ids
    }

    def _heuristic_and_feasible(
        sched_ids: list[str],
        trajs_map: dict[str, Trajectory4D],
        unsched: dict[str, int],
    ) -> float | None:
        """Admissible lower bound on remaining unscheduled flights; None if any flight is already unreachable."""
        h = 0.0
        for uid in unsched:
            uf = flights_by_id[uid]
            uinfo = noms[uid]
            t_sep_u = separation_time(
                (trajs_map[pid].faf_time_s, env.time_sep(flights_by_id[pid].wake, uf.wake))
                for pid in sched_ids
            )
            if t_sep_u > uinfo.t_max_s:
                return None
            forced_delay = max(0.0, t_sep_u - uinfo.t_nom_s)
            h += nom_fuel_cost[uid] + env.cost_weights.w_delay * forced_delay
        return h

    n_flights = len(fcfs_ids)
    for step in range(1, n_flights + 1):
        next_beam: list[_BeamState] = []
        for state in beam:
            eligible = cps_candidates(step, state.unscheduled, cfg.cps)
            if not eligible:
                continue
            scheduled_pairs = [
                (state.trajs[fid], flights_by_id[fid].wake) for fid in state.scheduled_ids
            ]
            for fid in eligible:
                flight = flights_by_id[fid]
                info = noms[fid]
                leaders = [
                    (state.trajs[pid].faf_time_s, env.time_sep(flights_by_id[pid].wake, flight.wake))
                    for pid in state.scheduled_ids
                ]
                t_sep = separation_time(leaders)
                t_slot = target_slot(t_sep, info.t_min_s, info.t_max_s)
                if t_slot is None:
                    continue
                # Target nominal when t_sep <= t_nom so uncontested flights fly cleanly
                t_target = max(t_slot, info.t_nom_s) if t_sep <= info.t_nom_s else t_slot
                extra = [incumbent_chains[fid]] if incumbent_chains and fid in incumbent_chains else None
                res, n_s = _evaluate_flight_candidates(
                    wave.wave_id,
                    flight,
                    info,
                    t_target,
                    scheduled_pairs,
                    wave.wind,
                    env,
                    sim,
                    weights,
                    motif_archive,
                    cfg,
                    rng,
                    widening_log,
                    extra_chains=extra,
                )
                total_sims += n_s
                if res is None:
                    continue
                tr, ch, f_cost, dr = res
                new_unsched = dict(state.unscheduled)
                del new_unsched[fid]
                new_trajs = dict(state.trajs)
                new_trajs[fid] = tr
                new_sched = [*state.scheduled_ids, fid]
                h_rem = _heuristic_and_feasible(new_sched, new_trajs, new_unsched)
                if h_rem is None:
                    continue
                new_chains = dict(state.chains)
                new_chains[fid] = ch
                new_g = state.cost + f_cost
                next_beam.append(
                    _BeamState(
                        scheduled_ids=new_sched,
                        trajs=new_trajs,
                        chains=new_chains,
                        cost=new_g,
                        f_score=new_g + h_rem,
                        drho=state.drho + dr,
                        unscheduled=new_unsched,
                    )
                )

        if not next_beam:
            beam = []
            break
        next_beam.sort(key=lambda s: s.f_score)
        beam = next_beam[: cfg.beam_width]

    if not beam:
        empty_rep = check_wave_feasibility(wave, {}, env)
        return WaveSolution(
            wave_id=wave.wave_id,
            feasible=False,
            trajectories={},
            chains={},
            feasibility=empty_rep,
            j_ops=math.inf,
            drho=env.grid.zeros(),
            surrogate=math.inf,
            sequence_order=(),
            widening_events=tuple(widening_log),
            n_sim_calls=total_sims,
        )

    best_state = beam[0]
    trajs = dict(best_state.trajs)
    chains = dict(best_state.chains)
    seq_order = tuple(best_state.scheduled_ids)

    # Step 4: 1-opt local refinement pass over top 2-3 highest-cost aircraft
    if cfg.run_1opt and len(trajs) >= 2:
        per_flight_costs = []
        for fid, tr in trajs.items():
            fc = flight_ops_cost(tr, nom_times[fid], env.cost_weights)
            if weights is not None:
                fc += float(np.vdot(w_arr, env.grid.occupancy(tr.xyz)))
            per_flight_costs.append((fc, fid))
        per_flight_costs.sort(reverse=True)
        for _cur_fc, fid in per_flight_costs[: cfg.n_1opt_flights]:
            flight = flights_by_id[fid]
            info = noms[fid]
            others = [(trajs[oid], flights_by_id[oid].wake) for oid in trajs if oid != fid]
            # Target its current slot (or slightly earlier/later)
            cur_tr = trajs[fid]
            cur_dr = env.grid.occupancy(cur_tr.xyz)
            cur_total = flight_ops_cost(cur_tr, info.t_nom_s, env.cost_weights) + float(
                np.vdot(w_arr, cur_dr)
            )
            res, n_s = _evaluate_flight_candidates(
                wave.wave_id,
                flight,
                info,
                cur_tr.faf_time_s,
                others,
                wave.wind,
                env,
                sim,
                weights,
                motif_archive,
                cfg,
                rng,
                widening_log,
                extra_chains=[chains[fid]],
            )
            total_sims += n_s
            if res is not None:
                new_tr, new_ch, new_fc, _new_dr = res
                if new_fc + 1e-6 < cur_total:
                    trajs[fid] = new_tr
                    chains[fid] = new_ch

    rep = check_wave_feasibility(wave, trajs, env)
    drho = wave_occupancy(trajs, env.grid)
    j_ops = wave_ops_cost(trajs, nom_times, env) if rep.feasible else math.inf
    surr = surrogate_cost(j_ops, w_arr, drho) if rep.feasible else math.inf

    return WaveSolution(
        wave_id=wave.wave_id,
        feasible=rep.feasible,
        trajectories=trajs,
        chains=chains,
        feasibility=rep,
        j_ops=j_ops,
        drho=drho,
        surrogate=surr,
        sequence_order=seq_order,
        widening_events=tuple(widening_log),
        n_sim_calls=total_sims,
    )
