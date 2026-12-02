"""Priority-ordered CPS beam sequencer with 2-stage evaluation, widening, and 1-opt (plan §3.3)."""

from __future__ import annotations

import math
from dataclasses import dataclass, replace
from typing import NamedTuple

import numpy as np
from numpy.typing import NDArray

from mountaincarve.env import (
    FAF_SPACING_TOL_S,
    ArrivalFlight,
    ArrivalWave,
    FeasibilityReport,
    TmaEnvironment,
    Trajectory4D,
    WakeClass,
    check_trajectory_against_scheduled,
    check_wave_feasibility,
    count_crossings_against,
    env_runway_ident,
    env_runway_spec,
    env_stream_key,
    flight_ops_cost,
    wave_occupancy,
    wave_ops_cost,
)
from mountaincarve.inner.candidates import DonorRoute, MotifLookup, generate_candidates
from mountaincarve.inner.cps import cps_candidates, separation_time, target_slot
from mountaincarve.inner.grammar import EditChain
from mountaincarve.inner.prescreen import prescreen_candidates
from mountaincarve.inner.price_path import price_paths
from mountaincarve.inner.simulator import NominalFlightInfo, StrangetideSimulator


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
    structural_cost_scale: float = 1.0
    trust_nm: float = 25.0
    seed: int = 0
    n_alternatives: int = 3  # verified candidates (distinct FAF times) kept per expansion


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


class _Cand(NamedTuple):
    traj: Trajectory4D
    chain: EditChain
    cost: float
    drho: NDArray[np.float64]


@dataclass
class _BeamState:
    scheduled_ids: list[str]
    trajs: dict[str, Trajectory4D]
    chains: dict[str, EditChain]
    cost: float
    f_score: float  # g(state) + admissible heuristic h(state) for fair cross-subset beam ranking
    unscheduled: dict[str, int]  # flight_id -> FCFS rank (1-based)


_ALT_MIN_DT_S = 5.0  # kept alternatives must differ in FAF time by at least this much


def _crossing_exclude_nm(env: TmaEnvironment) -> float:
    """Final-box exclusion used by ``wave_ops_cost`` (keeps incremental and full counts equal)."""
    return env.faf_gate.min_stabilized_nm + 0.5


def _realized_order(trajs: dict[str, Trajectory4D]) -> tuple[str, ...]:
    """Flight ids sorted by realized FAF time (ties by id)."""
    return tuple(sorted(trajs, key=lambda fid: (trajs[fid].faf_time_s, fid)))


def _realized_cps_violations(
    trajs: dict[str, Trajectory4D],
    fcfs_rank: dict[str, int],
    cps: int,
    rwy_of: dict[str, str] | None = None,
) -> list[str]:
    """Flights whose realized per-runway FAF rank is farther than ``cps`` from FCFS rank."""
    out = []
    if rwy_of is None or len(set(rwy_of.values())) <= 1:
        for pos, fid in enumerate(_realized_order(trajs), start=1):
            if abs(pos - fcfs_rank[fid]) > cps:
                out.append(f"{fid}: realized FAF rank {pos} vs FCFS rank {fcfs_rank[fid]} (cps={cps})")
        return out
    by_rwy: dict[str, dict[str, Trajectory4D]] = {}
    for fid, tr in trajs.items():
        by_rwy.setdefault(rwy_of[fid], {})[fid] = tr
    for rwy, r_trajs in sorted(by_rwy.items()):
        for pos, fid in enumerate(_realized_order(r_trajs), start=1):
            if abs(pos - fcfs_rank[fid]) > cps:
                out.append(
                    f"{fid} ({rwy}): realized FAF rank {pos} vs FCFS rank {fcfs_rank[fid]} (cps={cps})"
                )
    return out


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
    t_floor_s: float | None = None,
    t_ceil_s: float | None = None,
    n_keep: int = 1,
    guided: dict[int, tuple[EditChain, ...]] | None = None,
    donors: tuple[DonorRoute, ...] = (),
) -> tuple[list[_Cand], int]:
    """2-stage candidate evaluation with tiered widening on failure (plan §3.3 step 3).

    ``t_floor_s`` / ``t_ceil_s`` bound the realized FAF time (separation floor from the flights
    that must land before, ceiling from those that must land after). Returns up to ``n_keep``
    verified candidates ordered by cost, with FAF times at least ``_ALT_MIN_DT_S`` apart.
    """
    rwy = env_runway_spec(env, flight.runway)
    mkey = env_stream_key(env, flight.entry_fix, flight.runway)
    dt_req = max(0.0, t_slot_s - nom_info.t_nom_s)
    requested_bucket = dt_req * flight.entry_cas_kt * 1.12 / (3600 * env.grid.cell_nm)
    priced = guided[min(guided, key=lambda k: abs(k-requested_bucket))] if guided else ()
    chains = generate_candidates(
        flight,
        dt_req,
        motif_archive=motif_archive,
        rng=rng,
        n_candidates=cfg.n_candidates,
        expanded=False,
        incumbent=extra_chains[0] if extra_chains else None,
        guided=priced,
        trust_nm=cfg.trust_nm,
        donors=donors,
        runway=rwy,
        motif_key=mkey,
    )
    extra_chains = list(extra_chains or [])
    if nom_info.reference_chain != EditChain():
        extra_chains.append(nom_info.reference_chain)
    if extra_chains:
        seen = set(chains)
        for ch in extra_chains:
            if ch not in seen:
                chains.insert(0, ch)
                seen.add(ch)

    has_w = weights is not None and bool(np.any(weights > 0.0))
    n_sims = 0
    sched_trajs = [tr for tr, _ in scheduled]
    use_cross = env.cost_weights.w_cross > 0.0 and bool(sched_trajs)
    excl_nm = _crossing_exclude_nm(env)

    def pick_best(cand_chains: list[EditChain]) -> list[_Cand]:
        nonlocal n_sims
        if not cand_chains:
            return []
        trajs = sim.simulate_chains_batch(flight, cand_chains, wind)
        n_sims += len(cand_chains)
        ok_cands: list[_Cand] = []
        for ch, tr in zip(cand_chains, trajs, strict=True):
            if t_floor_s is not None and tr.faf_time_s < t_floor_s - FAF_SPACING_TOL_S:
                continue
            if t_ceil_s is not None and tr.faf_time_s > t_ceil_s + FAF_SPACING_TOL_S:
                continue
            ok, _ = check_trajectory_against_scheduled(tr, flight.wake, scheduled, env)
            if not ok:
                continue
            dr = env.grid.occupancy(tr.xyz)
            n_cross = (
                count_crossings_against(
                    tr,
                    sched_trajs,
                    vertical_thresh_ft=env.vertical_sep_ft,
                    exclude_final_nm=excl_nm,
                    env=env,
                )
                if use_cross
                else 0
            )
            f_cost = flight_ops_cost(tr, nom_info.t_nom_s, env.cost_weights, n_cross)
            f_cost += (cfg.structural_cost_scale - 1) * env.cost_weights.w_tok * ch.n_structural
            if has_w and weights is not None:
                f_cost += float(np.vdot(weights, dr))
            ok_cands.append(_Cand(tr, ch, f_cost, dr))
        ok_cands.sort(key=lambda c: c.cost)
        kept: list[_Cand] = []
        for c in ok_cands:
            if all(abs(c.traj.faf_time_s - k.traj.faf_time_s) >= _ALT_MIN_DT_S for k in kept):
                kept.append(c)
            if len(kept) >= n_keep:
                break
        return kept

    if cfg.disable_prescreen:
        res = pick_best(chains)
        if not res:
            widening_log.append(
                WideningEvent(
                    wave_id,
                    flight.flight_id,
                    tier=3,
                    recovered=False,
                    reason="all candidates failed (prescreen disabled)",
                )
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
        structural_cost_scale=cfg.structural_cost_scale,
        t_floor_s=t_floor_s,
    )

    # Stage 2: Top-K survivors
    top_chains = [r.chain for r in survivors[: cfg.top_k]]
    best = pick_best(top_chains)
    if best:
        return best, n_sims

    # Tier 1 widening: remaining Stage 1 survivors
    rem_chains = [r.chain for r in survivors[cfg.top_k :]]
    if rem_chains:
        best = pick_best(rem_chains)
        if best:
            widening_log.append(
                WideningEvent(
                    wave_id,
                    flight.flight_id,
                    tier=1,
                    recovered=True,
                    reason="recovered in remaining Stage-1 survivors",
                )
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
        incumbent=extra_chains[0] if extra_chains else None,
        guided=priced,
        trust_nm=cfg.trust_nm,
        donors=donors,
        runway=rwy,
        motif_key=mkey,
    )
    already_tested = set(top_chains) | set(rem_chains)
    fresh_exp = [c for c in expanded_chains if c not in already_tested]
    already_tested.update(fresh_exp)
    # Also include previously rejected Stage 1 chains (without keep-out hit)
    for r in rejected:
        if not r.keepout_hit and r.chain not in already_tested:
            fresh_exp.append(r.chain)
            already_tested.add(r.chain)

    exp_surv, exp_rej = prescreen_candidates(
        flight,
        fresh_exp,
        nom_info,
        t_slot_s,
        env,
        weights,
        eta_tol_s=cfg.widened_eta_tol_s,
        structural_cost_scale=cfg.structural_cost_scale,
        t_floor_s=t_floor_s,
    )
    # Simulate survivors in score order. A coarse ETA must never consume the
    # verification budget of a reachable late arrival.
    queue = [r.chain for r in exp_surv]
    queue.extend(r.chain for r in exp_rej if r.geom.valid and not r.keepout_hit)
    chunk = max(16, cfg.top_k * 3)
    for start in range(0, len(queue), chunk):
        best = pick_best(queue[start:start+chunk])
        if best:
            break
    if best:
        widening_log.append(
            WideningEvent(
                wave_id,
                flight.flight_id,
                tier=2,
                recovered=True,
                reason="recovered in Tier-2 relaxed+expanded batch",
            )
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
    return [], n_sims


def solve_wave(
    wave: ArrivalWave,
    env: TmaEnvironment,
    sim: StrangetideSimulator,
    weights: NDArray[np.float64] | None = None,
    *,
    motif_archive: MotifLookup | None = None,
    config: SequencerConfig | None = None,
    incumbent_chains: dict[str, EditChain] | None = None,
    donors: tuple[DonorRoute, ...] = (),
) -> WaveSolution:
    """Solve a single arrival wave using CPS beam search + 1-opt refinement (plan §3.3).

    Beam placement forces every flight to land after everything already scheduled, so the
    realized FAF order equals the placement order. 1-opt keeps each flight between its realized
    neighbours and accepts a swap only if the wave stays feasible and the full objective
    (``J_ops`` incl. crossings, plus the occupancy term) strictly drops. Acceptance re-checks
    the realized FAF rank of every flight against its FCFS rank (``|diff| <= cps``).
    """
    cfg = config or SequencerConfig()
    rng = np.random.default_rng(cfg.seed)
    noms = sim.get_wave_nominals(wave)
    flights_by_id = {f.flight_id: f for f in wave.flights}

    # Per-runway FCFS order by nominal FAF ETA (1-based ranks within each runway)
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

    w_arr = weights if weights is not None else env.grid.zeros()
    widening_log: list[WideningEvent] = []
    total_sims = 0

    guided = ({fid: price_paths(f, noms[fid], env, w_arr) for fid, f in flights_by_id.items()}
              if np.any(w_arr) else {})

    def _objective(tm: dict[str, Trajectory4D]) -> float:
        """Full true objective: ``J_ops`` (with crossings) + occupancy term."""
        struct_cost = ((cfg.structural_cost_scale - 1) * env.cost_weights.w_tok
                       * sum(tr.n_structural for tr in tm.values()))
        return wave_ops_cost(tm, nom_times, env) + struct_cost + float(
            np.vdot(w_arr, wave_occupancy(tm, env.grid))
        )

    def _wave_ok(tm: dict[str, Trajectory4D]) -> bool:
        return check_wave_feasibility(wave, tm, env).feasible and not _realized_cps_violations(
            tm, fcfs_rank, cfg.cps, rwy_of
        )

    incumbent = None
    if incumbent_chains is not None and set(incumbent_chains) == set(fcfs_ids):
        tm = {f.flight_id: sim.simulate_chains_batch(f, [incumbent_chains[f.flight_id]], wave.wind)[0]
              for f in wave.flights}
        total_sims += len(tm)
        if _wave_ok(tm):
            cost = _objective(tm)
            incumbent = _BeamState(list(_realized_order(tm)), tm, dict(incumbent_chains), cost, cost, {})

    beam: list[_BeamState] = [
        _BeamState(
            scheduled_ids=[],
            trajs={},
            chains={},
            cost=0.0,
            f_score=0.0,
            unscheduled=dict(fcfs_rank),
        )
    ]

    nom_fuel_cost = {
        fid: env.cost_weights.w_fuel * max(0.0, noms[fid].nominal_traj.fuel_kg) for fid in fcfs_ids
    }

    def _same_rwy_sep(sched_ids: list[str], trajs_map: dict[str, Trajectory4D], fid: str) -> float:
        r = rwy_of[fid]
        wake = flights_by_id[fid].wake
        return separation_time(
            (trajs_map[pid].faf_time_s, env.time_sep(flights_by_id[pid].wake, wake))
            for pid in sched_ids
            if rwy_of[pid] == r
        )

    def _eligible_for_state(state: _BeamState, step: int) -> list[str]:
        if not multi_rwy:
            return cps_candidates(step, state.unscheduled, cfg.cps)
        best_rwy: tuple[float, str, list[str]] | None = None
        active_rwys = sorted({rwy_of[fid] for fid in state.unscheduled})
        for r in active_rwys:
            step_r = 1 + sum(1 for pid in state.scheduled_ids if rwy_of[pid] == r)
            unsched_r = {fid: rank for fid, rank in state.unscheduled.items() if rwy_of[fid] == r}
            cands_r = cps_candidates(step_r, unsched_r, cfg.cps)
            if not cands_r:
                return []  # CPS deadline missed on this runway: prune state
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

    def _heuristic_and_feasible(
        sched_ids: list[str],
        trajs_map: dict[str, Trajectory4D],
        unsched: dict[str, int],
    ) -> float | None:
        """Admissible lower bound on remaining unscheduled flights; None if any is unreachable."""
        h = 0.0
        for uid in unsched:
            uinfo = noms[uid]
            t_sep_u = _same_rwy_sep(sched_ids, trajs_map, uid)
            if t_sep_u > uinfo.t_max_s:
                return None
            forced_delay = max(0.0, t_sep_u - uinfo.t_nom_s)
            h += nom_fuel_cost[uid] + env.cost_weights.w_delay * forced_delay
        return h

    n_flights = len(fcfs_ids)
    failure = ""
    for step in range(1, n_flights + 1):
        next_beam: list[_BeamState] = []
        for state in beam:
            eligible = _eligible_for_state(state, step)
            if not eligible:
                continue
            scheduled_pairs = [
                (state.trajs[fid], flights_by_id[fid].wake) for fid in state.scheduled_ids
            ]
            for fid in eligible:
                flight = flights_by_id[fid]
                info = noms[fid]
                t_sep = _same_rwy_sep(state.scheduled_ids, state.trajs, fid)
                t_slot = target_slot(t_sep, info.t_min_s, info.t_max_s)
                if t_slot is None:
                    continue
                # Target nominal when t_sep <= t_nom so uncontested flights fly cleanly
                t_target = max(t_slot, info.t_nom_s) if t_sep <= info.t_nom_s else t_slot
                extra = (
                    [incumbent_chains[fid]]
                    if incumbent_chains and fid in incumbent_chains
                    else None
                )
                # Must land after every already-scheduled flight on the SAME runway
                floor = t_sep if math.isfinite(t_sep) else None
                cands, n_s = _evaluate_flight_candidates(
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
                    guided=guided.get(fid),
                    t_floor_s=floor,
                    n_keep=max(1, cfg.n_alternatives),
                    donors=donors,
                )
                total_sims += n_s
                new_unsched = dict(state.unscheduled)
                del new_unsched[fid]
                new_sched = [*state.scheduled_ids, fid]
                for cand in cands:
                    new_trajs = dict(state.trajs)
                    new_trajs[fid] = cand.traj
                    h_rem = _heuristic_and_feasible(new_sched, new_trajs, new_unsched)
                    if h_rem is None:
                        continue
                    new_chains = dict(state.chains)
                    new_chains[fid] = cand.chain
                    new_g = state.cost + cand.cost
                    next_beam.append(
                        _BeamState(
                            scheduled_ids=new_sched,
                            trajs=new_trajs,
                            chains=new_chains,
                            cost=new_g,
                            f_score=new_g + h_rem,
                            unscheduled=new_unsched,
                        )
                    )

        if not next_beam:
            attempted = sorted({fid for state in beam for fid in _eligible_for_state(state, step)})
            failure = f"beam emptied at step {step}/{n_flights} for {', '.join(attempted)}"
            beam = []
            break
        next_beam.sort(key=lambda s: s.f_score)
        beam = next_beam[: cfg.beam_width]

    if incumbent is not None and (not beam or incumbent.cost <= _objective(beam[0].trajs)):
        beam = [incumbent]
    if not beam:
        empty_rep = check_wave_feasibility(wave, {}, env)
        return WaveSolution(
            wave_id=wave.wave_id,
            feasible=False,
            trajectories={},
            chains={},
            feasibility=replace(empty_rep, reasons=(failure, *empty_rep.reasons)),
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
            cur_tr = trajs[fid]
            # Keep the flight between its realized same-runway neighbours
            same_rwy_trajs = {oid: tr for oid, tr in trajs.items() if rwy_of[oid] == rwy_of[fid]}
            order = _realized_order(same_rwy_trajs)
            pos = order.index(fid)
            floor = separation_time(
                (trajs[p].faf_time_s, env.time_sep(flights_by_id[p].wake, flight.wake))
                for p in order[:pos]
            )
            ceil = min(
                (
                    trajs[s].faf_time_s - env.time_sep(flight.wake, flights_by_id[s].wake)
                    for s in order[pos + 1 :]
                ),
                default=math.inf,
            )
            cur_total = _objective(trajs)
            cands, n_s = _evaluate_flight_candidates(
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
                guided=guided.get(fid),
                t_floor_s=floor if math.isfinite(floor) else None,
                t_ceil_s=ceil if math.isfinite(ceil) else None,
                n_keep=max(1, cfg.n_alternatives),
                donors=donors,
            )
            total_sims += n_s
            for cand in cands:
                trial = dict(trajs)
                trial[fid] = cand.traj
                if _wave_ok(trial) and _objective(trial) + 1e-6 < cur_total:
                    trajs = trial
                    chains[fid] = cand.chain
                    break

    rep = check_wave_feasibility(wave, trajs, env)
    seq_order = _realized_order(trajs)
    cps_viol = _realized_cps_violations(trajs, fcfs_rank, cfg.cps, rwy_of)
    if cps_viol:
        rep = replace(
            rep,
            feasible=False,
            reasons=(*rep.reasons, *(f"CPS realized-order violation: {v}" for v in cps_viol)),
        )
    drho = wave_occupancy(trajs, env.grid)
    j_ops = wave_ops_cost(trajs, nom_times, env) if rep.feasible else math.inf
    surr = _objective(trajs) if rep.feasible else math.inf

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
