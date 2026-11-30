# Feature map: `src/mountaincarve/chart`

Phase 2: chart extraction and chart-bound sequencing (plan §4.2). Entry points: `extract.extract_chart`, `sequencer.solve_wave_on_chart`, `polish.polish_chart`.

## `extract.py` (§4.2)
- `TransitionGraph`: ordered 3D cell transitions (segments subdivided so no cell is skipped; out-of-grid gaps break the chain), turn triples, visits. Data model: `ChartBranch`, `ProcedureChart`, `PruningDecision`, `UnassignedFlight`.
- Clustering: per entry fix, greedy 3D clustering on resampled signatures (mean lateral distance plus an altitude term weighted so flows 1,000 ft or more apart are not fused). Clusters beyond `max_branches_per_stream` are never merged; their flights are reported in `ProcedureChart.unassigned`.
- Centerline: an observed member within `0.75 NM` of the cluster medoid (`_select_centerline`), chosen by highest upstream-only mean `phase1.rho` (excluding the final approach box) so edge outliers cannot hijack a dense trunk. Entry-coverage tie-breaking in `_select_cluster_representatives` also ranks by medoid centrality + upstream density.
- Merge-tree construction: `_add_multi_entry_feeders` splits multi-entry trunk clusters whose entries lie farther than `entry_capture_nm` from the trunk IF into Y-feeders merging onto a shared trunk fix (`<FIX>_M*`), and `_snap_branches_to_trunks` snaps lower-support converging branches onto shared merge fixes and downstream trunk nodes of higher-support trunks (pruning any unshared orphan merge nodes afterward).
- Fitting scores observed RDP prefixes and a physics-only RF final on the full track. The JOIN station comes from the source edit when available. Minimum leg length and bank radius constrain the fit. Transition support, turn support and maximum deviation are checked against the recorded 3D paths.
- Clusters start at the observed member with the densest neighbourhood at the existing 3D tolerance. Overflow is reported explicitly. Replay uses the incoming RF tangent to check the JOIN angle.
- Replay-gated pruning (`replay_prune=True`): if any feasible wave fails chart-only replay on the initial `max_branches_per_stream` clusters and overflow clusters exist, overflow clusters are fitted and promoted into the candidate pool when they recover wave completion. `_prune_rare_branches` then tests branches below `rare_frac` of their stream (never the last branch of a stream), keeping a branch if there are no affected waves, any affected baseline replay is not chart-only feasible, any reduced replay is infeasible, or worst per-wave cost degradation exceeds `max_degradation_frac`. If any stream still exceeds `max_branches_per_stream`, `_enforce_branch_budget` greedily drops the branch whose removal maximizes chart-only completed waves, remaining support, and minimal ops-cost increase. Every decision is logged in `pruning_log`.
- `extract_chart` rebuilds `unassigned` and fit-threshold notes for the retained branches only, then appends `validate_chart` violations (reported, never fatal) to `validation`.

## `validate.py`
- `validate_branch` / `validate_chart` return `ChartViolation(branch_id, kind, detail)`. Checks: structure (IF first, JOIN on the negative x-axis, FAF origin), minimum leg length, RF radius against `R_min` at `max_cas_kt`, RF endpoint/tangent consistency, final length and alignment, JOIN turn at most 30 deg, keep-out clearance (uses `alt_profile_ft` when present, otherwise the zone's altitude band), and, for charts, 1,000 ft separation at lateral crossings between branches (a missing altitude profile is itself a violation).

## `sequencer.py` (§4.2, §6 M1)
- `solve_wave_on_chart(wave, chart, env, sim, config=ChartSequencerConfig)` returns `ChartWaveSolution`.
- Entry capture: a flight may use a branch only if its entry is within `entry_capture_nm` of the charted IF; it flies ENTRY to the first charted fix (connector length recorded as `entry_offset_nm`).
- Levers (`ChartLever`) = route x CAS in `CHART_CAS_OPTIONS_KT`. `turn_in_node`: full branch, or leave at a charted upstream node then fly direct to the charted intercept fix. `turn_in_distance`: also leave at fractions (`turn_in_fractions`) of the longest charted TF leg upstream of the intercept fix; falls back to node levers if there is no eligible leg. RF arcs are never replaced by a chord. Turn-ins are skipped if the turn at the intercept fix exceeds `max_intercept_turn_deg` or the charted leg into JOIN exceeds `max_join_angle_deg`.
- Lever audit: `assigned_levers` (branch, kind, CAS, entry offset, turn-in node or leg and fraction); `assigned_branches` is the branch per flight.
- Beam search: levers are simulated once per flight and filtered by FAF gate and keep-outs; placement must land after every placed leader; crossing cost via `count_crossings_against`; `require_on_chart=True` in checks. No 1-opt pass.
- Fallback reporting: with `allow_off_chart_fallback` a failed wave is re-solved by the chart-neutral `solve_wave`, trajectories are marked `off_chart`, and the result has `chart_only_feasible=False`, `feasible_with_fallback`, `n_off_chart_interventions`. Failure reasons are in `feasibility.reasons`.
- `build_hand_designed_merge_chart`: hand-built baseline with a nominal and an extended branch per entry fix (no altitude profiles; `validation` carries the geometry validator findings). Downwind streams get a longer downwind/base; upstream feeders get a bypass dogleg ahead of the entry (`_bypass_dogleg_fix`: chord midpoint advanced by the initial banked turn's tangent lead and offset by `HAND_BYPASS_OFFSET_NM`, away from the FAF unless that side enters a keep-out) that joins the final 6 NM further out.

## `polish.py` (§4.2)
- `polish_chart`: coordinate search over interior TF node `(x, y)`; nodes adjacent to an RF arc are excluded.
- Paired acceptance: a candidate must complete every wave the incumbent completes, and either more waves or the same waves at lower mean `J_ops` (`COST_TOL`). Only waves with a flight at the edited entry fix are re-solved.
- Validator gate: a candidate is rejected if the edited branch gains violations of any kind (`n_rejected_invalid`); existing violations are tolerated.
- Step halves after a pass without improvement, down to `min_step_nm`, within `max_evals`. Scoring uses `config` or beam 2 / cps 2.

## Known limitations
- Default fit thresholds (`max_dev_nm` 4, support 0.6 / 0.5, `cluster_tol_nm` 4.5, `rare_frac` 0.15) are untested on real Phase 1 output.
- Geometry limits come from prototype constants (`PROTO_*`), and `validate_chart` does not gate extraction: violations are reported only.
- All chart levers use constant CAS from a fixed option list; one synthetic aircraft model for all types.
- Entry capture can leave a flight without any on-chart lever even when a branch exists for its entry fix (reported in the failure reason); the hand-designed chart is anchored at median entry points.
- Polish moves only TF coordinates (no altitude or RF changes), and its validator gate only blocks new violations; cross-branch crossing altitude is not re-checked per move.
- Extraction replays and polish scoring use beam 2 unless a config is passed.
