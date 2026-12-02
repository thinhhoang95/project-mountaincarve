"""Phase 1 outer loop: annealed exploration + fixed-objective MM final stage (plan §4.1)."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, replace

import numpy as np
from numpy.typing import NDArray

from mountaincarve.env import (
    ArrivalWave,
    TmaEnvironment,
    env_is_multi_runway,
    env_runway_spec,
    env_stream_key,
    flight_ops_cost,
)
from mountaincarve.inner.candidates import DonorRoute
from mountaincarve.inner.grammar import MAX_OFFSET_NM, Arc, EditChain, Fix, Vector
from mountaincarve.inner.sequencer import SequencerConfig, WaveSolution, solve_wave
from mountaincarve.inner.simulator import StrangetideSimulator
from mountaincarve.outer.motifs import MotifArchive
from mountaincarve.outer.observer import Phase1Observer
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
    """Telemetry for one outer iteration (Stage 1 exploration or Stage 2 fixed-objective MM).

    Exploration rows: ``n_feasible``/``n_infeasible`` count this iteration's solves.
    MM rows: ``n_waves_eval``/``n_feasible`` are within the frozen cohort and
    ``n_excluded`` counts waves outside it.
    """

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
    # --- appended fields (defaults keep old call sites working) ---
    # penalty minus the penalty of an all-zero field under the same params and smoother
    # (the empty-grid constant ``lam * n_cells * eps**alpha`` carries no information).
    penalty_excess: float = 0.0
    n_excluded: int = 0  # MM rows: waves outside the MM cohort
    # Exploration: waves that failed this iteration but keep a retained feasible incumbent.
    # MM: cohort waves whose proposed candidate was infeasible (incumbent kept).
    n_failed_retained: int = 0


@dataclass(frozen=True)
class Phase1Result:
    """Output of Phase 1 trail-formation MM."""

    waves: tuple[ArrivalWave, ...]
    solutions: dict[str, WaveSolution]  # wave_id -> accepted (cohort) or last attempted solution
    feasible_wave_ids: tuple[str, ...]
    infeasible_wave_ids: tuple[str, ...]
    rho: NDArray[np.float64]
    weights: NDArray[np.float64]
    motif_archive: MotifArchive
    history: tuple[IterationRecord, ...]
    mm_objective_monotone: bool | None  # None: fewer than two objective values (no comparison)
    final_params: PenaltyParams
    final_smoother: GaussianSmoother | None
    mm_wave_ids: tuple[str, ...] = ()  # frozen MM cohort
    excluded_wave_ids: tuple[str, ...] = ()  # no feasible solution even after retries
    mm_status: str = "not_run"  # "full_bank" | "subset" | "not_run"
    mm_objectives: tuple[float, ...] = ()  # unrounded objective trace incl. initial value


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


# (wave_id, flight_id, entry_fix, delay_s, chain, ops_cost)
_MotifRec = tuple[str, str, str, float, EditChain, float]


def _wave_seed(base: int, phase: int, iteration: int, wave_idx: int) -> int:
    """Collision-free 64-bit seed from (base, phase, iteration, stable wave index)."""
    ss = np.random.SeedSequence([int(base) & 0xFFFFFFFF, phase, iteration, wave_idx])
    return int(ss.generate_state(1, dtype=np.uint64)[0])


def _motif_records(
    wave: ArrivalWave,
    sol: WaveSolution,
    sim: StrangetideSimulator,
    env: TmaEnvironment,
    *,
    structural_only: bool = True,
) -> list[_MotifRec]:
    if not sol.feasible:
        return []
    noms = sim.get_wave_nominals(wave)
    out: list[_MotifRec] = []
    for f in wave.flights:
        tr = sol.trajectories.get(f.flight_id)
        ch = sol.chains.get(f.flight_id)
        if tr is None or ch is None:
            continue
        if structural_only and any(isinstance(t, (Vector, Arc)) for t in ch.tokens):
            continue
        t_nom = noms[f.flight_id].t_nom_s
        delay = max(0.0, tr.faf_time_s - t_nom)
        cost = flight_ops_cost(tr, t_nom, env.cost_weights)
        out.append(
            (wave.wave_id, f.flight_id, env_stream_key(env, f.entry_fix, f.runway), delay, ch, cost)
        )
    return out


def _extract_donor_pool(
    waves_by_id: dict[str, ArrivalWave],
    sols: dict[str, WaveSolution],
    env: TmaEnvironment,
) -> tuple[DonorRoute, ...]:
    """Distill upstream waypoint suffixes from accepted routes for intercept-and-reuse.

    Groups near-identical upstream corridors (quantized to 1.0 NM) to track support counts
    while preserving both high-support trunks and low-support singletons as crossover donors.
    """
    counts: dict[tuple[str, str, float, tuple[tuple[int, int], ...]], list[DonorRoute]] = {}
    for wid in sorted(sols):
        sol = sols[wid]
        wave = waves_by_id.get(wid)
        if not sol.feasible or wave is None:
            continue
        for f in wave.flights:
            tr = sol.trajectories.get(f.flight_id)
            ch = sol.chains.get(f.flight_id)
            if tr is None or ch is None:
                continue
            rwy = env_runway_spec(env, f.runway)
            x_cut = -(rwy.faf_gate.min_stabilized_nm + 1.0)
            xy = np.asarray(tr.xyz[:, :2], dtype=float)
            lxy = rwy.to_local_xy(xy)
            keep = ~((lxy[:, 0] >= x_cut) & (np.abs(lxy[:, 1]) <= 1.0))
            pts = xy[keep] if int(np.sum(keep)) >= 2 else xy
            if len(pts) < 2:
                continue
            seg = np.diff(pts, axis=0)
            cum = np.r_[0.0, np.cumsum(np.hypot(seg[:, 0], seg[:, 1]))]
            total = float(cum[-1])
            if total < 6.0:
                continue
            fixes = tuple(
                Fix(
                    round(float(np.interp(frac * total, cum, pts[:, 0])), 2),
                    round(float(np.interp(frac * total, cum, pts[:, 1])), 2),
                )
                for frac in (0.30, 0.55, 0.80)
            )
            s_join = round(float(ch.join.s_join_nm), 1)
            rwy_key = f.runway if env_is_multi_runway(env) else ""
            key = (f.entry_fix, rwy_key, s_join, tuple((round(p.x_nm), round(p.y_nm)) for p in fixes))
            counts.setdefault(key, []).append(
                DonorRoute(f.entry_fix, fixes, s_join, 1, runway=rwy_key)
            )
    donors = [
        DonorRoute(
            items[0].entry_fix,
            items[0].fixes,
            items[0].s_join_nm,
            support=len(items),
            runway=items[0].runway,
        )
        for items in counts.values()
    ]
    donors.sort(key=lambda d: (-d.support, d.entry_fix, d.runway, d.s_join_nm, d.fixes))
    return tuple(donors)


def _apply_motifs(archive: MotifArchive, recs: list[_MotifRec], iteration: int) -> None:
    """Apply buffered records in canonical (wave_id, flight_id) order, independent of wave order."""
    for _, _, entry, delay, ch, cost in sorted(recs, key=lambda r: (r[0], r[1])):
        archive.record(entry, delay, ch, cost, iteration=iteration)


def _widened(base: SequencerConfig, cfg: Phase1Config, seed: int) -> SequencerConfig:
    return replace(
        base,
        beam_width=max(
            base.beam_width + 1, int(math.ceil(base.beam_width * cfg.retry_beam_factor))
        ),
        n_candidates=max(
            base.n_candidates + 1, int(math.ceil(base.n_candidates * cfg.retry_cand_factor))
        ),
        top_k=max(base.top_k + 1, int(math.ceil(base.top_k * cfg.retry_topk_factor))),
        seed=seed,
    )


def _solution_key(sol: WaveSolution) -> tuple[tuple[str, ...], tuple[tuple[str, EditChain], ...]]:
    """Canonical deduplication key for a complete feasible wave solution."""
    return (sol.sequence_order, tuple(sorted(sol.chains.items())))


def _archive_add(
    archive: dict[str, list[WaveSolution]],
    sol: WaveSolution,
    *,
    max_size: int,
    keep_key: tuple[tuple[str, ...], tuple[tuple[str, EditChain], ...]] | None = None,
) -> None:
    """Record a complete feasible wave solution in the per-wave archive (bounded, deduplicated)."""
    if not sol.feasible or max_size <= 0:
        return
    bucket = archive.setdefault(sol.wave_id, [])
    key = _solution_key(sol)
    for i, existing in enumerate(bucket):
        if _solution_key(existing) == key:
            if sol.j_ops < existing.j_ops - 1e-9:
                bucket[i] = sol
            return
    bucket.append(sol)
    if len(bucket) > max_size:
        # Preserve the lowest-j_ops half and most-recent half (plus any protected incumbent).
        n_cheap = max(1, max_size // 2)
        cheap_idx = set(sorted(range(len(bucket)), key=lambda i: bucket[i].j_ops)[:n_cheap])
        keep_idx = set(cheap_idx)
        for i in range(len(bucket) - 1, -1, -1):
            if keep_key is not None and _solution_key(bucket[i]) == keep_key:
                keep_idx.add(i)
        for i in range(len(bucket) - 1, -1, -1):
            if len(keep_idx) >= max_size:
                break
            keep_idx.add(i)
        # Trim if keep_key pushed us 1 over max_size
        while len(keep_idx) > max_size:
            drop = max(
                (i for i in keep_idx if keep_key is None or _solution_key(bucket[i]) != keep_key),
                key=lambda i: bucket[i].j_ops,
            )
            keep_idx.remove(drop)
        archive[sol.wave_id] = [bucket[i] for i in sorted(keep_idx)]


def exact_objective_pass(
    mm_waves: Sequence[ArrivalWave],
    accepted: dict[str, WaveSolution],
    wave_archive: dict[str, list[WaveSolution]],
    final_params: PenaltyParams,
    final_smoother: GaussianSmoother | None,
    *,
    max_passes: int = 4,
    tol: float = 1e-9,
) -> tuple[NDArray[np.float64], int, list[str]]:
    """Sequential coordinate descent over archived feasible solutions against the exact objective.

    Each accepted replacement updates ``accepted[wid]`` and mean occupancy ``rho`` immediately,
    strictly decreasing ``mean(j_ops) + penalty_value(rho, final_params, final_smoother)``.
    Returns ``(rho, n_updates, updated_wave_ids)``.
    """
    n = len(mm_waves)
    if n == 0:
        raise ValueError("mm_waves must be non-empty")
    rho = sum(accepted[w.wave_id].drho for w in mm_waves) / n
    sum_j = float(sum(accepted[w.wave_id].j_ops for w in mm_waves))
    cur_obj = sum_j / n + penalty_value(rho, final_params, final_smoother)
    total_updates = 0
    updated_wids: list[str] = []

    for _ in range(max_passes):
        pass_updates = 0
        for wave in mm_waves:
            wid = wave.wave_id
            cands = wave_archive.get(wid)
            if not cands or len(cands) <= 1:
                continue
            inc = accepted[wid]
            inc_key = _solution_key(inc)
            best_cand: WaveSolution | None = None
            best_rho: NDArray[np.float64] | None = None
            best_obj = cur_obj
            for cand in cands:
                if not cand.feasible or _solution_key(cand) == inc_key:
                    continue
                cand_rho = np.maximum(0.0, rho + (cand.drho - inc.drho) / n)
                cand_obj = (sum_j + cand.j_ops - inc.j_ops) / n + penalty_value(
                    cand_rho, final_params, final_smoother
                )
                if cand_obj < best_obj - tol:
                    best_obj = cand_obj
                    best_cand = cand
                    best_rho = cand_rho
            if best_cand is not None and best_rho is not None:
                accepted[wid] = best_cand
                rho = best_rho
                sum_j += best_cand.j_ops - inc.j_ops
                cur_obj = best_obj
                pass_updates += 1
                total_updates += 1
                if wid not in updated_wids:
                    updated_wids.append(wid)
        if pass_updates == 0:
            break
    return rho, total_updates, updated_wids


def run_phase1(
    waves: Sequence[ArrivalWave],
    env: TmaEnvironment,
    sim: StrangetideSimulator,
    *,
    config: Phase1Config | None = None,
    seq_config: SequencerConfig | None = None,
    observer: Phase1Observer | None = None,
) -> Phase1Result:
    """Execute Phase 1: Stage 1 Annealed Exploration + Stage 2 Fixed-Objective MM.

    ``observer`` receives live telemetry hooks (see ``outer/observer.py``); it never
    changes the optimization.
    """
    cfg = config or Phase1Config()
    base_seq = seq_config or SequencerConfig()
    obs = observer or Phase1Observer()
    wave_list = list(waves)
    widx_of = {w.wave_id: i for i, w in enumerate(wave_list)}  # stable per-wave index
    archive = MotifArchive(max_per_bucket=cfg.motif_max_per_bucket, decay=cfg.motif_decay)

    rho = env.grid.zeros()
    best: dict[str, WaveSolution] = {}  # active feasible solution under the most recent prices
    last_attempt: dict[str, WaveSolution] = {}  # most recent solve (reporting for excluded waves)
    wave_archive: dict[str, list[WaveSolution]] = {}  # bounded feasible solution archive per wave
    waves_by_id = {w.wave_id: w for w in wave_list}
    history: list[IterationRecord] = []

    # ------------------------------------------------------------------
    # Stage 1: Annealed Exploration (heuristic continuation, EMA damped)
    # ------------------------------------------------------------------
    explore_steps = build_explore_schedule(cfg, len(wave_list))
    obs.on_run_start(wave_list, env, cfg, base_seq, explore_steps)
    for step in explore_steps:
        smoother = (
            GaussianSmoother(step.sigma_nm / env.grid.cell_nm)
            if step.sigma_nm > 0.0
            else None
        )
        p_step = PenaltyParams(lam=step.lam, alpha=step.alpha, eps=step.eps)
        w_k = mm_weights(rho, p_step, smoother) if step.lam else env.grid.zeros()
        trust = env.grid.cell_nm + step.trust_fraction * (MAX_OFFSET_NM - env.grid.cell_nm)
        batch = _stratified_batch(wave_list, step.batch_size)
        obs.on_iteration_start(
            step.iteration,
            step.stage,
            {
                "lam": step.lam,
                "alpha": step.alpha,
                "eps": step.eps,
                "sigma_nm": step.sigma_nm,
                "eta": step.eta,
                "batch_size": step.batch_size,
                "w_tok_struct": env.cost_weights.w_tok * step.structural_cost_scale,
                "trust_nm": trust,
            },
            w_k,
            [w.wave_id for w in batch],
        )
        feas_sols: list[WaveSolution] = []
        n_updates = 0
        n_infeas = 0
        n_failed_retained = 0
        recs: list[_MotifRec] = []
        donor_pool = (
            _extract_donor_pool(waves_by_id, best, env)
            if step.stage == "explore_B" and best
            else ()
        )
        for wave in batch:
            sc = replace(
                base_seq, seed=_wave_seed(base_seq.seed, 0, step.iteration, widx_of[wave.wave_id]),
                structural_cost_scale=step.structural_cost_scale, trust_nm=trust
            )
            inc = best.get(wave.wave_id)
            solve_kw: dict[str, object] = {
                "motif_archive": archive,
                "config": sc,
                "incumbent_chains": inc.chains if inc is not None else None,
            }
            if donor_pool:
                solve_kw["donors"] = donor_pool
            sol = solve_wave(wave, env, sim, w_k, **solve_kw)
            last_attempt[wave.wave_id] = sol
            def active_cost(candidate: WaveSolution) -> float:
                adjustment = ((step.structural_cost_scale - 1) * env.cost_weights.w_tok
                              * sum(c.n_structural for c in candidate.chains.values()))
                return candidate.j_ops + adjustment + float(np.vdot(w_k, candidate.drho))

            take = sol.feasible and (inc is None or active_cost(sol) < active_cost(inc) - 1e-9)
            obs.on_wave_solved(step.iteration, step.stage, wave, sol, accepted=take)
            if take:
                best[wave.wave_id] = sol
                n_updates += 1
                recs.extend(
                    _motif_records(
                        wave, sol, sim, env, structural_only=cfg.motif_structural_only
                    )
                )
            if sol.feasible:
                _archive_add(
                    wave_archive,
                    sol,
                    max_size=cfg.wave_archive_size,
                    keep_key=_solution_key(best[wave.wave_id]) if wave.wave_id in best else None,
                )
            if not sol.feasible:
                n_infeas += 1
                n_failed_retained += int(inc is not None)
            if wave.wave_id in best:
                feas_sols.append(best[wave.wave_id])

        # Every wave in the batch saw the same archive snapshot; apply after the batch.
        _apply_motifs(archive, recs, step.iteration)
        archive.prune(current_iter=step.iteration, max_stale_iters=cfg.motif_max_stale_iters)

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
            pen_excess = pen - penalty_value(env.grid.zeros(), p_step, smoother)
        else:
            rel_chg = 0.0
            mean_j = math.inf
            pen = math.inf
            pen_excess = math.inf

        history.append(
            IterationRecord(
                iteration=step.iteration,
                stage=step.stage,
                n_waves_eval=len(batch),
                n_feasible=len(batch)-n_infeas,
                n_infeasible=n_infeas,
                n_accepted_updates=n_updates,
                mean_j_ops=mean_j,
                penalty=pen,
                total_objective=mean_j + pen if math.isfinite(mean_j) else math.inf,
                rel_rho_change=rel_chg,
                lam=step.lam,
                alpha=step.alpha,
                eps=step.eps,
                sigma_nm=step.sigma_nm,
                motif_count=archive.size(),
                penalty_excess=pen_excess,
                n_failed_retained=n_failed_retained,
            )
        )
        obs.on_iteration_end(history[-1], rho, w_k, {**last_attempt, **best})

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

    # Retry every wave without a feasible solution before freezing the bank:
    # (1) zero toll, (2) zero toll with a widened search and a different seed.
    n_explore = len(explore_steps)
    for phase in (1, 2):
        retry_ids = [w.wave_id for w in wave_list if w.wave_id not in best]
        if retry_ids:
            obs.on_iteration_start(n_explore, f"retry_{phase}", {"lam": 0.0}, None, retry_ids)
        recs = []
        for wave in wave_list:
            if wave.wave_id in best:
                continue
            seed = _wave_seed(base_seq.seed, phase, n_explore, widx_of[wave.wave_id])
            sc = replace(base_seq, seed=seed) if phase == 1 else _widened(base_seq, cfg, seed)
            sol = solve_wave(wave, env, sim, None, motif_archive=archive, config=sc)
            last_attempt[wave.wave_id] = sol
            obs.on_wave_solved(n_explore, f"retry_{phase}", wave, sol, accepted=sol.feasible)
            if sol.feasible:
                best[wave.wave_id] = sol
                _archive_add(wave_archive, sol, max_size=cfg.wave_archive_size)
                recs.extend(
                    _motif_records(
                        wave, sol, sim, env, structural_only=cfg.motif_structural_only
                    )
                )
        _apply_motifs(archive, recs, n_explore)
    archive.prune(current_iter=n_explore, max_stale_iters=cfg.motif_max_stale_iters)

    # Freeze the cohort: waves with a feasible solution. The rest are excluded and reported.
    mm_waves = [w for w in wave_list if w.wave_id in best]
    excl_waves = [w for w in wave_list if w.wave_id not in best]
    accepted: dict[str, WaveSolution] = dict(last_attempt)
    accepted.update(best)
    n_excl = len(excl_waves)

    mm_objectives: list[float] = []
    mm_iters_run = 0
    if mm_waves:
        # Exact occupancy from currently accepted trajectories (no EMA!)
        rho = sum(accepted[w.wave_id].drho for w in mm_waves) / len(mm_waves)
        prev_obj = float(np.mean([accepted[w.wave_id].j_ops for w in mm_waves])) + penalty_value(
            rho, final_params, final_smoother
        )
        mm_objectives.append(prev_obj)
        pen_zero = penalty_value(env.grid.zeros(), final_params, final_smoother)

        for k in range(cfg.mm_iters):
            iter_idx = n_explore + k
            w_k = mm_weights(rho, final_params, final_smoother)
            n_updates = 0
            n_failed = 0
            recs = []
            obs.on_iteration_start(
                iter_idx,
                "mm",
                {
                    "lam": final_params.lam,
                    "alpha": final_params.alpha,
                    "eps": final_params.eps,
                    "sigma_nm": cfg.mm_sigma_nm,
                    "w_tok_struct": env.cost_weights.w_tok,
                    "trust_nm": env.grid.cell_nm,
                    "batch_size": len(mm_waves),
                },
                w_k,
                [w.wave_id for w in mm_waves],
            )

            donor_pool = _extract_donor_pool(
                waves_by_id, {w.wave_id: accepted[w.wave_id] for w in mm_waves}, env
            )
            for wave in mm_waves:
                inc = accepted[wave.wave_id]
                sc = replace(
                    base_seq, trust_nm=env.grid.cell_nm, structural_cost_scale=1.0,
                    seed=_wave_seed(base_seq.seed, 3, iter_idx + 1, widx_of[wave.wave_id]),
                )
                solve_kw = {
                    "motif_archive": archive,
                    "config": sc,
                    "incumbent_chains": inc.chains,
                }
                if donor_pool:
                    solve_kw["donors"] = donor_pool
                cand = solve_wave(wave, env, sim, w_k, **solve_kw)
                if not cand.feasible:
                    n_failed += 1
                else:
                    _archive_add(
                        wave_archive,
                        cand,
                        max_size=cfg.wave_archive_size,
                        keep_key=_solution_key(inc),
                    )
                n_before = n_updates
                if mm_accept(cand.feasible, cand.j_ops, cand.drho, inc.j_ops, inc.drho, w_k):
                    # Accept only if strictly improving; prefer incumbent on exact tie
                    s_new = cand.j_ops + float(np.vdot(w_k, cand.drho))
                    s_inc = inc.j_ops + float(np.vdot(w_k, inc.drho))
                    if s_new < s_inc - 1e-9:
                        accepted[wave.wave_id] = cand
                        n_updates += 1
                        recs.extend(
                            _motif_records(
                                wave, cand, sim, env, structural_only=cfg.motif_structural_only
                            )
                        )
                obs.on_wave_solved(iter_idx, "mm", wave, cand, accepted=n_updates > n_before)

            if cfg.wave_archive_size > 0:
                rho_next, n_exact, exact_wids = exact_objective_pass(
                    mm_waves, accepted, wave_archive, final_params, final_smoother
                )
                n_updates += n_exact
                for wid in exact_wids:
                    recs.extend(
                        _motif_records(
                            waves_by_id[wid],
                            accepted[wid],
                            sim,
                            env,
                            structural_only=cfg.motif_structural_only,
                        )
                    )
            else:
                rho_next = sum(accepted[w.wave_id].drho for w in mm_waves) / len(mm_waves)

            _apply_motifs(archive, recs, iter_idx)
            archive.prune(current_iter=iter_idx, max_stale_iters=cfg.motif_max_stale_iters)
            mm_iters_run += 1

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
                    n_infeasible=0,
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
                    penalty_excess=pen - pen_zero,
                    n_excluded=n_excl,
                    n_failed_retained=n_failed,
                )
            )
            obs.on_iteration_end(history[-1], rho, w_k, accepted)

            obj_drop = prev_obj - total_obj
            prev_obj = total_obj
            if n_updates == 0 or (rel_chg < cfg.mm_rho_tol and obj_drop < cfg.mm_obj_tol):
                break

    final_w = mm_weights(rho, final_params, final_smoother) if mm_waves else env.grid.zeros()
    monotone: bool | None
    if len(mm_objectives) < 2:
        monotone = None
    else:
        monotone = all(
            mm_objectives[i + 1] <= mm_objectives[i] + 1e-6 for i in range(len(mm_objectives) - 1)
        )
    if not mm_waves or mm_iters_run == 0:
        status = "not_run"
    elif excl_waves:
        status = "subset"
    else:
        status = "full_bank"

    result = Phase1Result(
        waves=tuple(wave_list),
        solutions=accepted,
        feasible_wave_ids=tuple(w.wave_id for w in mm_waves),
        infeasible_wave_ids=tuple(w.wave_id for w in excl_waves),
        rho=rho,
        weights=final_w,
        motif_archive=archive,
        history=tuple(history),
        mm_objective_monotone=monotone,
        final_params=final_params,
        final_smoother=final_smoother,
        mm_wave_ids=tuple(w.wave_id for w in mm_waves),
        excluded_wave_ids=tuple(w.wave_id for w in excl_waves),
        mm_status=status,
        mm_objectives=tuple(mm_objectives),
    )
    obs.on_run_end(result)
    return result
