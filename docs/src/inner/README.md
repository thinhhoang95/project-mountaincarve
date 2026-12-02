# Feature map: `src/mountaincarve/inner`

Per-wave, chart-neutral sequencer (plan §3). Entry point: `sequencer.solve_wave`.

## `grammar.py` (§3.1)
- Tokens `Speed`, `Vector`, `Arc`; structural waypoints `Dogleg(s, d_nm)` (relative to base chord) and `Fix(x_nm, y_nm)` (absolute FAF-frame waypoint for intercept-and-reuse); `EditChain` (at most `MAX_TOKENS = 2` tactical tokens ordered by `t_start`, at most `MAX_STRUCTURAL = 3` structural waypoints); `StabilizedJoin(s_join_nm >= 4, intercept 20 or 30 deg)`.
- `Speed` is one constant descent CAS for the whole rollout and must have `t_start == 0`. `Vector`/`Arc` start at `max(t_start, completion of the previous token)`.

## `cps.py` (§3.3)
- `cps_candidates` (deadline pruning, forced placement), `separation_time`, `target_slot`. Ranks are 1-based FCFS ranks by nominal FAF ETA.

## `candidates.py` (§3.3, §5)
- `generate_candidates(flight, dt_req_s, motif_archive=, rng=, n_candidates=, expanded=, guided=, incumbent=, trust_nm=, donors=)`.
- `DonorRoute` and `intercept_reuse_candidates`: crossover proposals that fly `ENTRY -> Fix_k -> remaining donor suffix` using both high-support trunks and singleton donors from the current bank, compiling through `filleted_approach`. Local `trust_nm` perturbation supports both `Dogleg` and `Fix`.
- Samples continuous speed, vector and arc parameters, and one or two ordered structural waypoints. Signed offsets bracket the ellipse implied by requested extra distance on either side of the base tangent. Motifs take at most one quarter of the budget.
- Structural stations are fractions of the editable straight approach. Radius-limited fillets and an entry turn compile to explicit RF legs. Tactical activations walk the edited TF/RF legs by distance and preserve downstream structural stations. Both counts are available on the chain.
- The beam independently checks the complete incumbent against separation, CPS and the current wave objective. On collapse it reports the placement step and candidate flight IDs. Tier 2 verifies deduplicated candidates in batches, including geometrically valid ETA rejects on exhaustion.

## `prescreen.py` (§3.3, §6 M0)
- `prescreen_candidates(..., eta_tol_s=25, t_floor_s=None)`: keep-out test, ETA estimate, grid-weight integral, ops-cost estimate; returns `(survivors sorted by score, rejected)`.
- Floor semantics: `t_floor_s` is a hard separation floor, cut only if the estimate is below it by more than `FLOOR_MARGIN_S = 12 s`; arriving before the slot but after the floor is not penalized. `None` means no early-side cut. The late-side cut (`eta_err > eta_tol_s`) always applies. `allow_earlier_than_slot` is a deprecated alias.
- ETA model: `nominal_profile` builds a time-to-go versus distance-to-go and altitude profile from the cached flyable rollout; `estimate_faf_time_s` reads time at the candidate's path length (times `CORNER_FACTOR = 0.996`). Verified speed and stabilized-station probes calibrate the transit residual against distance and descent CAS. Falls back to constant speed when the nominal is unusable.
- `calibrate_prescreen`: simulates every candidate with the production prescreen call (same tolerance, floor derived by `floor_from_scheduled` unless given). `PrescreenCalibration` reports `false_rejection_rate`, `false_rejections_by_reason` (keep-out / early / late / invalid), `best_feasible_survived`, `best_feasible_in_topk`, `topk_miss`, `mean_eta_abs_err_s`, `mean_eta_signed_err_s`, `floor_s`.

## `simulator.py` (§3.1, §3.3)
- `build_edit_geometry` (IF/TF/RF nodes, JOIN), `nodes_to_flight_plan` (compiles optional `WaypointNode.alt_min_ft` / `alt_max_ft` into `PlanLeg.altitude`), `StrangetideSimulator` (`simulate_nodes_batch` with LRU cache / `simulate_chains_batch` via `simulate_many`, layered wind, cached `get_wave_nominals` with `t_nom_s`, `t_min_s`, `t_max_s`). Sets `cruise_pressure_altitude = entry_alt_ft` and matches `cruise_mach` / `climb_cas` to the target descent CAS (capped at 245 kt near 10,000 ft) so arrivals never climb above entry altitude or accelerate into the 250 kt / 10,000 ft speed limit.
- Token semantics: `Speed` only at `t_start == 0` (other values make the geometry invalid), because a Strangetide leg speed window is a crossing constraint with anticipated deceleration and cannot raise speed. A lateral token whose `t_start` has passed starts when the previous token completes; effective starts are in `EditGeometry.token_start_s`.
- The base route takes the shortest forward straight/tangent RF into the stabilized final. Both circle centers are considered at the planned turn radius. Large sweeps are split at 150 degrees. Edited routes use the same join.
- Nominal references are cached by full flight state and wind. A failed base triggers a search for the fastest individually flyable alternative. An empty feasible set has an infinite reference time and an empty scheduling window.
- Entry heading is `flight.entry_heading_deg` or the first leg of the nominal route, independent of the candidate route.
- Output sampling: `output_dt_s` (default 2 s) sets the rollout sample interval; event samples are always included.

## `sequencer.py` (§3.3)
- `solve_wave(wave, env, sim, weights, motif_archive=, config=SequencerConfig, incumbent_chains=)` returns `WaveSolution`.
- Beam places flights chronologically across active runways (picking the runway with earliest upcoming slot) and forces each flight after same-runway leaders; CPS bounds and FAF wake time spacing are enforced per runway while 4D separation and crossing costs check all already-scheduled flights across all runways. Beam ranking uses cost so far plus an admissible forced-delay/nominal-fuel heuristic. Candidate cost includes the crossing cost via `count_crossings_against`. `SequencerConfig.n_alternatives` keeps that many verified candidates (FAF times at least 5 s apart) per expansion.
- Tiered widening with `WideningEvent` log: tier 1 remaining survivors, tier 2 relaxed ETA tolerance plus expanded candidates, tier 3 terminal failure.
- 1-opt over the `n_1opt_flights` highest-cost flights, each held between its realized neighbours; a replacement is accepted only if the wave stays feasible, every flight's realized FAF rank is within `cps` of its FCFS rank, and the full objective (`J_ops` including crossings plus the occupancy term) drops by more than 1e-6.
- CPS is enforced on the realized order: `sequence_order` is the realized FAF order and a violation marks the solution infeasible.

## Known limitations
- One synthetic aircraft performance model for all types: every rollout copies Strangetide's `partial_descent.json` base scenario.
- `Speed` is a single constant descent CAS (clipped to 185-295 kt), not a speed schedule.
- Stage 1 ETA is a heuristic from the nominal profile; it can still reject truly feasible candidates (measure with `calibrate_prescreen`). Tier 2 re-screens rejected candidates with a looser tolerance.
- Beam search with 1-opt on at most `n_1opt_flights` flights is not optimal; no exactness claim.
- The token activation clock uses an approximate ground speed derived from CAS, not the simulated rollout.

## Price-guided proposals

`price_path.price_paths` runs eight-neighbour shortest paths to the base tangent at three distance-price trade-offs. Cell costs follow the simulated altitude profile and exclude keep-outs. The largest lateral deviation and largest remaining residual give one- and two-offset proposals. The sequencer scores these alongside local variations of accepted offsets, with full 4D verification.
