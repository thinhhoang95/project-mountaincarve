# Feature map: `src/mountaincarve/outer`

Phase 1 airspace-field evolution (plan §4.1, §5). Entry point: `phase1.run_phase1`.

## `schedule.py` (§4.1, §5)
- `Phase1Config`, `AnnealStep`, `build_explore_schedule`: Stage A (`lam = 0`, first `stage_a_frac` of exploration iterations; default `explore_iters=14`, `mm_iters=8`, `min_batch_size=6`) then Stage B continuation on `lam`, `alpha`, `eps`, `sigma` with growing batch size.
- Config also holds the MM stage settings (`mm_iters`, `lam_final`, ...), motif settings (including `motif_structural_only=True` to keep tactical `Vector`/`Arc` tokens out of `MotifArchive`), per-wave feasible archive cap (`wave_archive_size`), and the pre-MM retry factors (`retry_beam_factor`, `retry_cand_factor`, `retry_topk_factor`).

## `phase1.py` (§4.1)
- `run_phase1(waves, env, sim, config=, seq_config=, observer=)` returns `Phase1Result`.
- Exploration: each iteration solves a stratified batch (burst/nominal interleaved) with blurred-EMA tolls. Per-wave seeds come from `SeedSequence([base, phase, iteration, wave index])`. All waves in a batch see the same motif-archive snapshot; records are applied in (wave_id, flight_id) order after the batch, then the archive is pruned.
- The first zero-price iteration covers the full bank. Exploration ranks the incumbent and candidate at the same current toll and structural token price. The last accepted feasible routes drive occupancy, archive updates and the MM initializer. Proposal radius shrinks to one grid cell while structural cost rises from zero to the tactical rate. MM freezes the cached flyable reference, token prices and field parameters.
- Before MM, waves without a feasible solution are retried at zero toll, then at zero toll with a widened search (`_widened`) and a new seed. Waves still unsolved are excluded.
- MM runs on the frozen cohort of waves with a feasible solution: exact touching-majorizer weights from accepted occupancy, candidates accepted via `mm_accept` only if the surrogate strictly drops, incumbent kept otherwise. Every feasible solve across exploration, retries, and MM is also stored in a bounded per-wave archive (`_archive_add`); at the end of each MM iteration, `exact_objective_pass` performs sequential coordinate descent over archived solutions against the exact bank objective (updating mean occupancy immediately on each accepted swap), preserving strict monotone descent while recovering true improvements rejected by the linearized MM upper bound.
- `_extract_donor_pool` distills upstream waypoint suffixes (`DonorRoute`) from accepted routes (both popular trunks and singletons) once per `explore_B` / `mm` iteration so all waves in the batch see the same intercept-and-reuse donor snapshot.
- Result fields: `mm_wave_ids` (cohort), `excluded_wave_ids`, `mm_status` (`full_bank` / `subset` / `not_run`), `mm_objectives` (objective trace including the initial value), `mm_objective_monotone` (`None` with fewer than two values). `IterationRecord` adds `penalty_excess` (penalty minus the empty-grid penalty, the value comparable with `J_ops`), `n_excluded`, `n_failed_retained`.
- `observer=` hook: see `observer.py` (documented elsewhere); it does not change the optimization.

## `motifs.py` (§4.1, §5)
- `MotifArchive` keyed by `(entry_fix, delay_bucket_30s)`; `record`, `query`, `prune`, `size`.
- Priority = recency-weighted use count (`decay` per outer iteration) divided by `1 + mean_cost / 1000`; ties by mean cost then chain repr. Cost is the per-flight `J_ops` recorded with each use.
- `prune` evicts any motif unused for more than `max_stale_iters` regardless of use count, then trims each bucket to `max_per_bucket`.

## Known limitations
- MM descent is guaranteed only on the frozen cohort, which may be a subset of the bank (`mm_status == "subset"`); excluded waves are listed but not optimized.
- `lam_final` is not retuned; compare `penalty_excess`, not raw `penalty`, with `J_ops`.
- Exploration is heuristic continuation with EMA damping; only the MM stage has a monotonicity check. The result's `rho` and `weights` are those of the MM cohort.
- Solutions come from the inner beam sequencer, so MM improvement is relative to its incumbents, not a global optimum.
