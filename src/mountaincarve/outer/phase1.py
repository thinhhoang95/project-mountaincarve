"""Phase 1 outer loop: annealed exploration + fixed-objective MM final stage (plan §4.1)."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, replace

import numpy as np
from numpy.typing import NDArray

from mountaincarve.env import ArrivalWave, TmaEnvironment
from mountaincarve.inner.sequencer import SequencerConfig, WaveSolution, solve_wave
from mountaincarve.inner.simulator import StrangetideSimulator
from mountaincarve.outer.motifs import MotifArchive
from mountaincarve.outer.schedule import Phase1Config, build_explore_schedule
from mountaincarve.penalty import (
    GaussianSmoother,
    PenaltyParams,
    ema_update,
    mm_accept,
    mm_weights,
    penalty_value,
)


@dataclass(frozen=True)
class IterationRecord:
    """Telemetry for one outer iteration (Stage 1 exploration or Stage 2 fixed-objective MM)."""

    iteration: int
    stage: str  # "explore_A", "explore_B", "mm"
    n_waves_eval: int
    n_feasible: int
    n_infeasible: int
    n_accepted_updates: int
    mean_j_ops: float
    penalty: float
    total_objective: float
    rel_rho_change: float
    lam: float
    alpha: float
    eps: float
    sigma_nm: float
    motif_count: int


@dataclass(frozen=True)
class Phase1Result:
    """Output of Phase 1 trail-formation MM."""

    waves: tuple[ArrivalWave, ...]
    solutions: dict[str, WaveSolution]  # wave_id -> accepted solution
    feasible_wave_ids: tuple[str, ...]
    infeasible_wave_ids: tuple[str, ...]
    rho: NDArray[np.float64]
    weights: NDArray[np.float64]
    motif_archive: MotifArchive
    history: tuple[IterationRecord, ...]
    mm_objective_monotone: bool
    final_params: PenaltyParams
    final_smoother: GaussianSmoother | None


def _stratified_batch(waves: Sequence[ArrivalWave], batch_size: int) -> list[ArrivalWave]:
    """Deterministic stratified subset (CRN) interleaving burst and nominal waves."""
    if batch_size >= len(waves):
        return list(waves)
    bursts = [w for w in waves if w.kind == "burst"]
    others = [w for w in waves if w.kind != "burst"]
    interleaved: list[ArrivalWave] = []
    ib = io = 0
    while len(interleaved) < batch_size and (ib < len(bursts) or io < len(others)):
        if ib < len(bursts):
            interleaved.append(bursts[ib])
            ib += 1
        if len(interleaved) < batch_size and io < len(others):
            interleaved.append(others[io])
            io += 1
    return interleaved


def _record_motifs(
    archive: MotifArchive,
    wave: ArrivalWave,
    sol: WaveSolution,
    sim: StrangetideSimulator,
    iteration: int,
) -> None:
    if not sol.feasible:
        return
    noms = sim.get_wave_nominals(wave)
    for f in wave.flights:
        tr = sol.trajectories.get(f.flight_id)
        ch = sol.chains.get(f.flight_id)
        if tr is None or ch is None:
            continue
        delay = max(0.0, tr.faf_time_s - noms[f.flight_id].t_nom_s)
        archive.record(f.entry_fix, delay, ch, tr.fuel_kg + 1.5 * delay, iteration=iteration)


def run_phase1(
    waves: Sequence[ArrivalWave],
    env: TmaEnvironment,
    sim: StrangetideSimulator,
    *,
    config: Phase1Config | None = None,
    seq_config: SequencerConfig | None = None,
) -> Phase1Result:
    """Execute Phase 1: Stage 1 Annealed Exploration + Stage 2 Fixed-Objective MM."""
    cfg = config or Phase1Config()
    base_seq = seq_config or SequencerConfig()
    wave_list = list(waves)
    archive = MotifArchive(max_per_bucket=cfg.motif_max_per_bucket)

    rho = env.grid.zeros()
    accepted: dict[str, WaveSolution] = {}
    history: list[IterationRecord] = []

    # ------------------------------------------------------------------
    # Stage 1: Annealed Exploration (heuristic continuation, EMA damped)
    # ------------------------------------------------------------------
    explore_steps = build_explore_schedule(cfg, len(wave_list))
    for step in explore_steps:
        smoother = (
            GaussianSmoother(step.sigma_nm / env.grid.cell_nm)
            if step.sigma_nm > 0.0
            else None
        )
        p_step = PenaltyParams(lam=step.lam, alpha=step.alpha, eps=step.eps)
        if step.lam > 0.0:
            rho_tilde = smoother(rho) if smoother is not None else rho
            w_k = step.lam * step.alpha * (rho_tilde + step.eps) ** (step.alpha - 1.0)
        else:
            w_k = env.grid.zeros()

        batch = _stratified_batch(wave_list, step.batch_size)
        feas_sols: list[WaveSolution] = []
        n_infeas = 0
        for b_idx, wave in enumerate(batch):
            sc = replace(base_seq, seed=base_seq.seed + step.iteration * 100 + b_idx)
            inc = accepted.get(wave.wave_id)
            sol = solve_wave(
                wave,
                env,
                sim,
                w_k,
                motif_archive=archive,
                config=sc,
                incumbent_chains=inc.chains if inc and inc.feasible else None,
            )
            if sol.feasible:
                feas_sols.append(sol)
                accepted[wave.wave_id] = sol
                _record_motifs(archive, wave, sol, sim, step.iteration)
            else:
                n_infeas += 1

        archive.prune(current_iter=step.iteration)

        if feas_sols:
            rho_new = sum(s.drho for s in feas_sols) / len(feas_sols)
            prev_norm = float(np.sum(np.abs(rho)))
            rho_next = ema_update(rho, rho_new, step.eta) if prev_norm > 0.0 else rho_new
            rel_chg = (
                float(np.sum(np.abs(rho_next - rho))) / prev_norm if prev_norm > 0.0 else 1.0
            )
            rho = rho_next
            mean_j = float(np.mean([s.j_ops for s in feas_sols]))
            pen = penalty_value(rho, p_step, smoother)
        else:
            rel_chg = 0.0
            mean_j = math.inf
            pen = math.inf

        history.append(
            IterationRecord(
                iteration=step.iteration,
                stage=step.stage,
                n_waves_eval=len(batch),
                n_feasible=len(feas_sols),
                n_infeasible=n_infeas,
                n_accepted_updates=len(feas_sols),
                mean_j_ops=mean_j,
                penalty=pen,
                total_objective=mean_j + pen if math.isfinite(mean_j) else math.inf,
                rel_rho_change=rel_chg,
                lam=step.lam,
                alpha=step.alpha,
                eps=step.eps,
                sigma_nm=step.sigma_nm,
                motif_count=archive.size(),
            )
        )

    # ------------------------------------------------------------------
    # Stage 2: Fixed-Objective MM Final Stage (guaranteed monotone descent)
    # ------------------------------------------------------------------
    final_params = PenaltyParams(
        lam=cfg.lam_final, alpha=cfg.alpha_final, eps=cfg.eps_final
    )
    final_smoother = (
        GaussianSmoother(cfg.mm_sigma_nm / env.grid.cell_nm)
        if cfg.mm_sigma_nm > 0.0
        else None
    )

    # Ensure every wave in the full frozen bank has been evaluated at least once
    init_w = (
        mm_weights(rho, final_params, final_smoother)
        if float(np.sum(rho)) > 0.0
        else env.grid.zeros()
    )
    for b_idx, wave in enumerate(wave_list):
        if wave.wave_id not in accepted or not accepted[wave.wave_id].feasible:
            sc = replace(base_seq, seed=base_seq.seed + 9000 + b_idx)
            sol = solve_wave(wave, env, sim, init_w, motif_archive=archive, config=sc)
            accepted[wave.wave_id] = sol
            if sol.feasible:
                _record_motifs(archive, wave, sol, sim, len(explore_steps))

    # Freeze the feasible wave bank for exact MM descent (infeasible waves reported separately)
    mm_waves = [w for w in wave_list if accepted.get(w.wave_id) and accepted[w.wave_id].feasible]
    infeas_waves = [w for w in wave_list if not (accepted.get(w.wave_id) and accepted[w.wave_id].feasible)]

    mm_objectives: list[float] = []
    if mm_waves:
        # Exact occupancy from currently accepted trajectories (no EMA!)
        rho = sum(accepted[w.wave_id].drho for w in mm_waves) / len(mm_waves)
        prev_obj = float(np.mean([accepted[w.wave_id].j_ops for w in mm_waves])) + penalty_value(
            rho, final_params, final_smoother
        )
        mm_objectives.append(prev_obj)

        for k in range(cfg.mm_iters):
            iter_idx = len(explore_steps) + k
            w_k = mm_weights(rho, final_params, final_smoother)
            n_updates = 0

            for b_idx, wave in enumerate(mm_waves):
                inc = accepted[wave.wave_id]
                sc = replace(base_seq, seed=base_seq.seed + (iter_idx + 1) * 100 + b_idx)
                cand = solve_wave(
                    wave,
                    env,
                    sim,
                    w_k,
                    motif_archive=archive,
                    config=sc,
                    incumbent_chains=inc.chains,
                )
                if mm_accept(cand.feasible, cand.j_ops, cand.drho, inc.j_ops, inc.drho, w_k):
                    # Accept only if strictly improving or equal; prefer incumbent on exact tie
                    s_new = cand.j_ops + float(np.vdot(w_k, cand.drho))
                    s_inc = inc.j_ops + float(np.vdot(w_k, inc.drho))
                    if s_new < s_inc - 1e-9:
                        accepted[wave.wave_id] = cand
                        n_updates += 1
                        _record_motifs(archive, wave, cand, sim, iter_idx)

            rho_next = sum(accepted[w.wave_id].drho for w in mm_waves) / len(mm_waves)
            prev_norm = float(np.sum(np.abs(rho)))
            rel_chg = (
                float(np.sum(np.abs(rho_next - rho))) / prev_norm if prev_norm > 0.0 else 0.0
            )
            rho = rho_next
            mean_j = float(np.mean([accepted[w.wave_id].j_ops for w in mm_waves]))
            pen = penalty_value(rho, final_params, final_smoother)
            total_obj = mean_j + pen
            mm_objectives.append(total_obj)

            history.append(
                IterationRecord(
                    iteration=iter_idx,
                    stage="mm",
                    n_waves_eval=len(mm_waves),
                    n_feasible=len(mm_waves),
                    n_infeasible=len(infeas_waves),
                    n_accepted_updates=n_updates,
                    mean_j_ops=mean_j,
                    penalty=pen,
                    total_objective=total_obj,
                    rel_rho_change=rel_chg,
                    lam=final_params.lam,
                    alpha=final_params.alpha,
                    eps=final_params.eps,
                    sigma_nm=cfg.mm_sigma_nm,
                    motif_count=archive.size(),
                )
            )

            obj_drop = prev_obj - total_obj
            prev_obj = total_obj
            if n_updates == 0 or (rel_chg < cfg.mm_rho_tol and obj_drop < cfg.mm_obj_tol):
                break

    final_w = mm_weights(rho, final_params, final_smoother) if mm_waves else env.grid.zeros()
    monotone = all(
        mm_objectives[i + 1] <= mm_objectives[i] + 1e-6 for i in range(len(mm_objectives) - 1)
    )

    return Phase1Result(
        waves=tuple(wave_list),
        solutions=accepted,
        feasible_wave_ids=tuple(w.wave_id for w in mm_waves),
        infeasible_wave_ids=tuple(w.wave_id for w in infeas_waves),
        rho=rho,
        weights=final_w,
        motif_archive=archive,
        history=tuple(history),
        mm_objective_monotone=monotone,
        final_params=final_params,
        final_smoother=final_smoother,
    )
