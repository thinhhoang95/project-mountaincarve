# Feature map: `src/mountaincarve`

Descriptions below reflect the source as read, not the design plan: where the code deviates from
the plan or has a known limitation it is stated in the module entry or in the sub-directory
"Known limitations". Section numbers refer to
[the implementation plan](../plans/1128_elaborted_implementation_for_tma_design.md).

| Module | Plan | Contents |
| :--- | :--- | :--- |
| `_strangetide.py` | - | Locates and imports the staged strangetide package; source/build dir overrides |
| `frame.py` | §2, §6 M0 | `FafFrame`: bidirectional WGS-84 `(lat, lon)` <-> FAF `(x_nm, y_nm)` wrapper over `strangetide.geo.LocalTangentPlane` and heading conversions |
| `grid.py` | §2 | `Grid3D`: FAF-frame `(x, y)` cells and altitude bands; vectorized midpoint subdivision and arc-length occupancy of a 3D polyline |
| `penalty.py` | §2, §4.1 | `PenaltyParams`, `GaussianSmoother` (self-adjoint per-band blur), `penalty_value`, `mm_weights` (`G^T`-exact), `surrogate_cost`, `mm_accept`, `ema_update` |
| `env.py` | §3.2, §6 M0 | Environment, hard wave feasibility and soft cost; details below |
| `metrics.py` | §3.2, §6 M1 | Paired policy metrics and reporting; details below |
| `inner/` | §3 | Per-wave chart-neutral sequencer: edit grammar, CPS, Strangetide adapter, Stage 1 prescreen, candidate generator, CPS beam search with 1-opt; see [inner/README.md](inner/README.md) |
| `outer/` | §4.1, §5 | Motif archive, annealing schedule, two-stage Phase 1 loop (annealed exploration, then fixed-objective MM on a frozen cohort); see [outer/README.md](outer/README.md) |
| `chart/` | §4.2 | Phase 2: transition graph and chart extraction, geometry validator, chart-bound sequencer and hand-designed baseline, coordinate polish; see [chart/README.md](chart/README.md) |
| `monitor/` | - | Live run monitoring: `RunRecorder` (Phase 1 observer writing manifest / event stream / per-iteration snapshots) and a stdlib-HTTP single-page dashboard (grid fields, prices, trajectories, topology, plan preview, convergence, schedule, sanity checks); see [monitor/README.md](monitor/README.md) |
| `adsb/` | - | OpenSky ADS-B download, arrival demand extraction, and real-data `ArrivalWave` / KDFW 18R environment builder (`waves.py`); see [adsb/README.md](adsb/README.md) |

## `env.py`

- `Trajectory4D.n_structural` records the structural share of the total edit count; `ArrivalFlight.runway` and `Trajectory4D.runway` identify the target landing runway in multi-runway runs. Types include `RunwaySpec` (per-runway FAF position, inbound course angle, `FafGate`, and local/global 2D transforms in the shared TMA frame), `TmaEnvironment` (optional `runways` tuple and opt-in `independent_parallel_sep_nm`, with `env_*` duck-typed helpers), `KeepOutZone`, `FafGate`, `OpsCostWeights`, `WindSpec`, `ArrivalFlight`, `ArrivalWave`, `Trajectory4D`, `FeasibilityReport`.
- `check_wave_feasibility(wave, trajectories, env, require_on_chart=)`: hard acceptance rule. Reports missing flights, sim failures, per-runway FAF-gate failures, keep-out hits, 4D separation conflicts, per-runway FAF time-spacing violations (`FeasibilityReport.faf_spacing_violations`, kept apart from `separation_conflicts`) and `n_off_chart`.
- FAF gate: `check_faf_gate` plus `stabilized_final_length_nm` judged on the flown ground track in each runway's local frame (`|ly| <= final_xtrack_tol_nm`, track within `final_heading_tol_deg` of `+lx`, strictly increasing `lx`). Required length is `min_stabilized_nm - FafGate.stabilized_len_tol_nm` (default 0.1 NM).
- Separation: `check_pair_separation` is exact for piecewise-linear trajectories (closed-form scan per interval; `dt_s` is accepted and ignored). `check_pair_separation_wake` picks the horizontal minimum per interval from the aircraft that is physically ahead (smaller remaining path to its own end), adding leader-change crossover times. When `env.independent_parallel_sep_nm` is set (opt-in KDFW-specific FAA 4,300 ft / 0.71 NM rule) and two flights land on distinct parallel runways ≥ that spacing, horizontal separation is waived strictly for `t >= max(t_est_a, t_est_b)` once both are established on final (`_established_on_final_time_s`), while full 3 NM / 1,000 ft separation holds everywhere earlier including turn-on. FAF time spacing is checked per runway by FAF order with only `FAF_SPACING_TOL_S = 1e-6` slack.
- Keep-outs: `KeepOutZone.violated_by` clips each segment to the altitude band and tests it against the polygon edges; boundary contact is a violation.
- `J_ops`: `flight_ops_cost`, `wave_ops_cost`. Crossings: `count_coaltitude_crossings` and `count_crossings_against` (per-placement count; summing over sequential placements equals the full count). Occupancy and crossing counting clip each segment at the flight's own runway final-box boundary (`lx >= -exclude_final_nm`, `|ly| <= 1`) instead of masking vertices. `wave_occupancy(..., exclude_final_nm=, env=)`.

## `metrics.py`

- `PolicyWaveEval`, `PolicySummary`, `build_policy_eval`, `summarize_policy`.
- Incomplete waves, fallback-only waves and off-chart flights are counted separately (`n_incomplete`, `n_fallback_waves`, `n_off_chart_flights`) and never enter fuel or delay; `j_ops` is NaN for non-complete waves.
- `paired_wave_ids` validation: `summarize_policy` raises `ValueError` if any paired ID is absent or not `complete_primary`; scored metrics use exactly that set. `n_scored` is the number of waves behind the fuel/delay/footprint numbers.
- Reports mean total fuel per wave, `mean_fuel_per_flight_kg`, mean/p90/p95/max delay, and upstream corridor concentration (HHI / effective cells, final box excluded; NaN when no upstream footprint).
