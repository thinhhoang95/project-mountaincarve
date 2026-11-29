# KDFW 18R Milestone 0 and Milestone 1 batch (2026-11-29_1612)

Real KDFW Runway 18R two-stream (NW + SW) ADS-B windows from the curated seasonal days, evaluated through Strangetide. Reproduce: `. .\scripts\env.ps1; uv run --no-sync python scripts\run_m1_kdfw_experiment.py --entry-capture-nm 12`. Inputs, git commits, every config and the selected waves are in `manifest.json`; per-wave, per-policy numbers, MM traces, chart node coordinates and lever audits are in `summary.json`.

| Experiment | Report | Headline |
| :--- | :--- | :--- |
| M0 | [exp01_m0_calibration.md](exp01_m0_calibration.md) | Wave bank, unperturbed direct-flight pressure, Stage 1 calibration (production-equivalent: 54 of 88 truly feasible candidates survive Stage 1 over the leaders+floor cases) |
| M1 policies | [exp02_m1_policy_comparison.md](exp02_m1_policy_comparison.md) | Complete waves: Free (single solve) 4/6; Phase 1 (lam_final=0) 5/6; Phase 1 (lam_final=12) 5/6; Extracted chart (turn_in_node) 5/6; Extracted chart (turn_in_distance) 5/6; Polished chart (turn_in_node) 5/6; Hand-designed chart (turn_in_node) 5/6. All-policy mutual set: 4/6 (3 nominal, 1 burst). Pairwise vs free (n, composition): Phase 1 (lam_final=0): 4 (3 nominal, 1 burst); Phase 1 (lam_final=12): 4 (3 nominal, 1 burst); Extracted chart (turn_in_node): 4 (3 nominal, 1 burst); Extracted chart (turn_in_distance): 4 (3 nominal, 1 burst); Polished chart (turn_in_node): 4 (3 nominal, 1 burst); Hand-designed chart (turn_in_node): 4 (3 nominal, 1 burst); ablation_lam0_vs_regularized: 5 (3 nominal, 2 burst). |
| Robustness | [exp03_robustness_one_factor.md](exp03_robustness_one_factor.md) | baseline: subset, cohort 5, 4 branches, chart-only 5/6; shifted_origin_only: subset, cohort 5, 4 branches, chart-only 5/6; seed_only: subset, cohort 5, 6 branches, chart-only 4/6 |
| Extraction diagnostic | [exp04_extraction_failure_diagnostic.md](exp04_extraction_failure_diagnostic.md) | no wave is served by free and missed by the extracted chart |
| Hand chart | [exp05_hand_chart_finding.md](exp05_hand_chart_finding.md) | Branches with no flyable lever: none |

## Key results

- Completion (chart-only for charts): Free (single solve) 4/6; Phase 1 (lam_final=0) 5/6; Phase 1 (lam_final=12) 5/6; Extracted chart (turn_in_node) 5/6; Extracted chart (turn_in_distance) 5/6; Polished chart (turn_in_node) 5/6; Hand-designed chart (turn_in_node) 5/6. Fallback and off-chart counts are in exp02 and never enter fuel/delay.
- Phase 1 lam_final=0: MM status `subset`, cohort 5, excluded burst_00/w012, MM updates accepted 1, objective trace 1781.80, 1728.87, 1728.87.
- Phase 1 regularized: MM status `subset`, cohort 5, excluded burst_00/w012, MM updates accepted 0, objective trace 52594.87, 52594.87 (descent held vacuously).
- Matched ablation: Phase 1 (lam_final=12) vs Phase 1 (lam_final=0) on their mutual set (n=5, 3 nominal, 2 burst): fuel 162.7 vs 161.4 kg/flight, mean delay 25.8 vs 24.3 s, p95 103.7 vs 103.7 s, mean J_ops 1826.0 vs 1728.9, upstream cells 266 vs 302, effective cells 102.8 vs 116.3.
- Phase 1 (lam_final=12) vs Free (single solve) on their mutual set (n=4, 3 nominal, 1 burst): fuel 157.4 vs 161.1 kg/flight, mean delay 12.9 vs 19.0 s, p95 54.2 vs 94.9 s, mean J_ops 1597.1 vs 1625.1, upstream cells 229 vs 277, effective cells 91.0 vs 118.0.
- Extracted chart (turn_in_node) vs Free (single solve) on their mutual set (n=4, 3 nominal, 1 burst): fuel 172.3 vs 161.1 kg/flight, mean delay 50.0 vs 19.0 s, p95 131.8 vs 94.9 s, mean J_ops 2065.7 vs 1625.1, upstream cells 172 vs 277, effective cells 88.8 vs 118.0.
- Extracted chart: 4 branches, 3 below the fit thresholds, 4 crossing-altitude violations, 0 unassigned flights (7 validation entries).
- Polished chart: 4 branches, 3 below the fit thresholds, 4 crossing-altitude violations, 0 unassigned flights (7 validation entries).
- Hand chart: 4 branches, 0 below the fit thresholds, 2 crossing-altitude violations, 0 unassigned flights (2 validation entries).
- Calibration (production-equivalent, 4 flights): best truly feasible candidate outside the top-K in 1 of 4 cases; per-case false-rejection rates are in exp01.
- Hand chart: chart-only complete 5/6 at capture 12 NM and 3/6 at 9 NM (its IF is the bank-median entry, some flights are farther than 9 NM); every branch has flyable levers (exp05).
- Wave bank: 6 waves (3 nominal, 3 burst), bursts time-compressed x0.75. Phase 1 regularized: MM status `subset`, cohort 5/6, monotone True; lam_final=0 ablation: `subset`, cohort 5/6, monotone True.
- Charts: extracted 4 branches, polished 4, hand 4. Chart numbers are chart-only with entry_capture_nm=12 (SENSITIVITY RUN: the main batch uses 9 NM; a wider radius lets a flight join a branch from farther off its charted IF, a looser reading of chart-only).
- Wall time 11.6 min.

## What is NOT established

- **Sample size**: 6 waves (one bank, one run per setting, 5-7 flights each). No confidence intervals; differences of a few percent are noise-level.
- **In-sample**: charts are extracted from, polished on and replayed on the same waves. This measures whether a chart can reproduce its own training traffic, not whether it generalizes. No held-out waves were used.
- **Paired set**: fuel/delay are compared only on waves complete under both policies (all-policy intersection, plus per-policy sets against the free sequencer). The paired tables state n_scored and how many are bursts; if a table holds no burst, it says nothing about congested traffic. Policies that complete fewer waves are not penalized in the fuel/delay columns: read completion first.
- **Bursts are synthetic in timing** (compressed windows, gaps ~25-40 s), probably harsher than any observed traffic; a free-sequencer failure there may reflect that, not weakness of a method.
- **Phase 1 cohort**: MM and charts only see the MM cohort; excluded waves are listed in exp02. When `mm_status` is `subset` the descent claim covers the subset only.
- **Regularization effect**: the matched lam_final 0 vs regularized comparison is one seed on one bank; the free-vs-Phase 1 gap also mixes in the outer loop.
- **Robustness**: one variant per factor, one seed; geometry distances indicate sensitivity, not variance.
- Hand-designed chart: every branch is flyable (exp05), but it is one simple untuned design (nominal + one bypass per stream, IF at the bank-median entry, no altitude profile), not an expert-built procedure.
- Entry points are projected onto a 38 NM circle, winds are a fixed 200/12 kt, wake classes are a deterministic hash of icao24 (not the real aircraft types).

