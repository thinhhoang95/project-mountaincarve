# Feature map: `src/mountaincarve/inner`

Per-wave, chart-neutral sequencer (plan §3). Entry point: `sequencer.solve_wave`.

## `grammar.py` (§3.1)
- Tokens `Speed`, `Vector`, `Arc`; `EditChain` (at most `MAX_TOKENS = 2`, ordered by `t_start`); `StabilizedJoin(s_join_nm >= 4, intercept 20 or 30 deg)`.
- `Speed` is one constant descent CAS for the whole rollout and must have `t_start == 0`. `Vector`/`Arc` start at `max(t_start, completion of the previous token)`.

## `cps.py` (§3.3)
- `cps_candidates` (deadline pruning, forced placement), `separation_time`, `target_slot`. Ranks are 1-based FCFS ranks by nominal FAF ETA.

## `candidates.py` (§3.3, §5)
- `generate_candidates(flight, dt_req_s, motif_archive=, rng=, n_candidates=, expanded=)`.
- Motifs take at most 50% of the budget. The nominal chain is always present. The remainder is split by family quotas (about 30% 1-token `Vector`, 15% 1-token `Arc`, 20% 2-token, 25% join/`Speed` core; unused quota spills over), then random exploratory edits fill any gap. Motifs come first in the returned list, then the nominal chain.

## `prescreen.py` (§3.3, §6 M0)
- `prescreen_candidates(..., eta_tol_s=25, t_floor_s=None)`: keep-out test, ETA estimate, grid-weight integral, ops-cost estimate; returns `(survivors sorted by score, rejected)`.
- Floor semantics: `t_floor_s` is a hard separation floor, cut only if the estimate is below it by more than `FLOOR_MARGIN_S = 12 s`; arriving before the slot but after the floor is not penalized. `None` means no early-side cut. The late-side cut (`eta_err > eta_tol_s`) always applies. `allow_earlier_than_slot` is a deprecated alias.
- ETA model: `nominal_profile` builds a time-to-go versus distance-to-go profile from the cached nominal rollout; `estimate_faf_time_s` reads it at the candidate's path length (times `CORNER_FACTOR = 0.996`). `Speed` edits are ignored in the estimate. Falls back to constant speed when the nominal is unusable.
- `calibrate_prescreen`: simulates every candidate with the production prescreen call (same tolerance, floor derived by `floor_from_scheduled` unless given). `PrescreenCalibration` reports `false_rejection_rate`, `false_rejections_by_reason` (keep-out / early / late / invalid), `best_feasible_survived`, `best_feasible_in_topk`, `topk_miss`, `mean_eta_abs_err_s`, `mean_eta_signed_err_s`, `floor_s`.

## `simulator.py` (§3.1, §3.3)
- `build_edit_geometry` (IF/TF/RF nodes, downwind/base turn, JOIN), `nodes_to_flight_plan`, `StrangetideSimulator` (`simulate_nodes_batch`/`simulate_chains_batch` via `simulate_many`, layered wind, cached `get_wave_nominals` with `t_nom_s`, `t_min_s`, `t_max_s`).
- Token semantics: `Speed` only at `t_start == 0` (other values make the geometry invalid), because a Strangetide leg speed window is a crossing constraint with anticipated deceleration and cannot raise speed. A lateral token whose `t_start` has passed starts when the previous token completes; effective starts are in `EditGeometry.token_start_s`.
- JOIN node sits `join_lead_nm(intercept)` upstream of `-s_join` so `s_join_nm` is the stabilized length actually flown.
- Entry heading is `flight.entry_heading_deg` or the first leg of the nominal route, independent of the candidate route.
- Output sampling: `output_dt_s` (default 2 s) sets the rollout sample interval; event samples are always included.

## `sequencer.py` (§3.3)
- `solve_wave(wave, env, sim, weights, motif_archive=, config=SequencerConfig, incumbent_chains=)` returns `WaveSolution`.
- Beam places each flight after everything already scheduled (floor = separation time of placed leaders), so realized FAF order equals placement order; beam ranking uses cost so far plus an admissible forced-delay/nominal-fuel heuristic. Candidate cost includes the crossing cost via `count_crossings_against`. `SequencerConfig.n_alternatives` keeps that many verified candidates (FAF times at least 5 s apart) per expansion.
- Tiered widening with `WideningEvent` log: tier 1 remaining survivors, tier 2 relaxed ETA tolerance plus expanded candidates, tier 3 terminal failure.
- 1-opt over the `n_1opt_flights` highest-cost flights, each held between its realized neighbours; a replacement is accepted only if the wave stays feasible, every flight's realized FAF rank is within `cps` of its FCFS rank, and the full objective (`J_ops` including crossings plus the occupancy term) drops by more than 1e-6.
- CPS is enforced on the realized order: `sequence_order` is the realized FAF order and a violation marks the solution infeasible.

## Known limitations
- One synthetic aircraft performance model for all types: every rollout copies Strangetide's `partial_descent.json` base scenario.
- `Speed` is a single constant descent CAS (clipped to 185-295 kt), not a speed schedule.
- Stage 1 ETA is a heuristic from the nominal profile; it can still reject truly feasible candidates (measure with `calibrate_prescreen`). Tier 2 re-screens rejected candidates with a looser tolerance.
- Beam search with 1-opt on at most `n_1opt_flights` flights is not optimal; no exactness claim.
- The token activation clock uses an approximate ground speed derived from CAS, not the simulated rollout.
