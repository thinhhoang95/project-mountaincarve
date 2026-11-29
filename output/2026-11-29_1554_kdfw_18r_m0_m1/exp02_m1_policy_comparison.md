# Experiment 2: Milestone 1 - policy comparison on KDFW 18R ADS-B waves

Bank: 6 waves (3 nominal, 3 burst); burst waves are time-compressed natural windows (see exp01). The chart is extracted from the same waves it is then replayed on: **in-sample** evaluation only.

## Policies and budgets

- One `SequencerConfig` (beam 3, cps 2, 36 candidates, top_k 6, eta_tol 35 s, 1-opt on, n_alternatives 3, seed 0) is used by the free sequencer and by BOTH Phase 1 runs.
- **Free (single solve)**: the operational baseline (one `solve_wave`, no outer loop).
- **Phase 1 (lam_final=0)** and **Phase 1 (lam_final=12)**: identical `Phase1Config` (explore_iters 4, mm_iters 5, min_batch_size 4), identical seeds and sequencer; they differ only in `lam_final`. Differences between them are attributable to the regularization; differences to Free mix the outer loop (motif reuse, incumbents, 1-opt budget) with regularization.
- Chart policies use ONE `ChartSequencerConfig` (beam 3, cps 2, entry_capture_nm=9) for pruning, polish, every replay and the hand chart; `turn_in_distance` differs only in the mode. Chart numbers are CHART-ONLY (no fallback). The fallback audit below is a separate replay.

## Primary gate: completion, fallback and off-chart flights (not fuel/delay)

| Policy | Complete (chart-only for charts) | Incomplete | Waves recovered only by off-chart fallback (audit) | Off-chart flights in audit | Branches |
| :--- | :---: | :---: | :---: | :---: | :---: |
| Free (single solve) | 4/6 | 2 | n/a (no chart) | n/a (no chart) | - |
| Phase 1 (lam_final=0) | 5/6 | 1 | n/a (no chart) | n/a (no chart) | - |
| Phase 1 (lam_final=12) | 5/6 | 1 | n/a (no chart) | n/a (no chart) | - |
| Extracted chart (turn_in_node) | 5/6 | 1 | 0 | 0 | 5 |
| Extracted chart (turn_in_distance) | 5/6 | 1 | 0 | 0 | 5 |
| Polished chart (turn_in_node) | 5/6 | 1 | 0 | 0 | 5 |
| Hand-designed chart (turn_in_node) | 3/6 | 3 | 2 | 13 | 4 |

Fallback audit = `allow_off_chart_fallback=True` replay with the same chart and config; fallback flights are `off_chart=True`, never counted as chart-only. Chart-only outcome identical in both replays: True.

## Per-wave outcomes (complete or not, first failure reason)

| Wave | Kind | Policy | Complete | Fallback audit | First failure reason |
| :--- | :---: | :---: | :---: | :---: | :---: |
| `burst_00_KDFW_18R_w012_burst` | burst | Free (single solve) | NO | - | missing 7 flights; aa88d2-1763572429: terminal failure after Tier-2 widening (dt_req=163.4s) |
| `burst_00_KDFW_18R_w012_burst` | burst | Phase 1 (lam_final=0) | NO | - | missing 7 flights; a1427f-1763572962: terminal failure after Tier-2 widening (dt_req=147.4s) |
| `burst_00_KDFW_18R_w012_burst` | burst | Phase 1 (lam_final=12) | NO | - | missing 7 flights; a1427f-1763572962: terminal failure after Tier-2 widening (dt_req=147.4s) |
| `burst_00_KDFW_18R_w012_burst` | burst | Extracted chart (turn_in_node) | NO | not recovered | beam emptied at step 5/7: aab396-1763572786: placing it leaves a later flight without a legal slot |
| `burst_00_KDFW_18R_w012_burst` | burst | Extracted chart (turn_in_distance) | NO | not recovered | beam emptied at step 5/7: aab396-1763572786: placing it leaves a later flight without a legal slot |
| `burst_00_KDFW_18R_w012_burst` | burst | Polished chart (turn_in_node) | NO | not recovered | beam emptied at step 5/7: aab396-1763572786: placing it leaves a later flight without a legal slot |
| `burst_00_KDFW_18R_w012_burst` | burst | Hand-designed chart (turn_in_node) | NO | not recovered | beam emptied at step 7/7: a1427f-1763572962: no lever fits after 1224s (4D sep conflict with a2af23-1763572884 (dh=4.10NM < 6.0NM, dv=3ft)) |
| `burst_01_KDFW_18R_w134_burst` | burst | Free (single solve) | yes | - | - |
| `burst_01_KDFW_18R_w134_burst` | burst | Phase 1 (lam_final=0) | yes | - | - |
| `burst_01_KDFW_18R_w134_burst` | burst | Phase 1 (lam_final=12) | yes | - | - |
| `burst_01_KDFW_18R_w134_burst` | burst | Extracted chart (turn_in_node) | yes | - | - |
| `burst_01_KDFW_18R_w134_burst` | burst | Extracted chart (turn_in_distance) | yes | - | - |
| `burst_01_KDFW_18R_w134_burst` | burst | Polished chart (turn_in_node) | yes | - | - |
| `burst_01_KDFW_18R_w134_burst` | burst | Hand-designed chart (turn_in_node) | yes | - | - |
| `burst_02_KDFW_18R_w020_burst` | burst | Free (single solve) | NO | - | missing 7 flights; a0d561-1763579883: terminal failure after Tier-2 widening (dt_req=266.6s) |
| `burst_02_KDFW_18R_w020_burst` | burst | Phase 1 (lam_final=0) | yes | - | - |
| `burst_02_KDFW_18R_w020_burst` | burst | Phase 1 (lam_final=12) | yes | - | - |
| `burst_02_KDFW_18R_w020_burst` | burst | Extracted chart (turn_in_node) | yes | - | - |
| `burst_02_KDFW_18R_w020_burst` | burst | Extracted chart (turn_in_distance) | yes | - | - |
| `burst_02_KDFW_18R_w020_burst` | burst | Polished chart (turn_in_node) | yes | - | - |
| `burst_02_KDFW_18R_w020_burst` | burst | Hand-designed chart (turn_in_node) | yes | - | - |
| `nominal_00_KDFW_18R_w026_nominal` | nominal | Free (single solve) | yes | - | - |
| `nominal_00_KDFW_18R_w026_nominal` | nominal | Phase 1 (lam_final=0) | yes | - | - |
| `nominal_00_KDFW_18R_w026_nominal` | nominal | Phase 1 (lam_final=12) | yes | - | - |
| `nominal_00_KDFW_18R_w026_nominal` | nominal | Extracted chart (turn_in_node) | yes | - | - |
| `nominal_00_KDFW_18R_w026_nominal` | nominal | Extracted chart (turn_in_distance) | yes | - | - |
| `nominal_00_KDFW_18R_w026_nominal` | nominal | Polished chart (turn_in_node) | yes | - | - |
| `nominal_00_KDFW_18R_w026_nominal` | nominal | Hand-designed chart (turn_in_node) | yes | - | - |
| `nominal_01_KDFW_18R_w144_nominal` | nominal | Free (single solve) | yes | - | - |
| `nominal_01_KDFW_18R_w144_nominal` | nominal | Phase 1 (lam_final=0) | yes | - | - |
| `nominal_01_KDFW_18R_w144_nominal` | nominal | Phase 1 (lam_final=12) | yes | - | - |
| `nominal_01_KDFW_18R_w144_nominal` | nominal | Extracted chart (turn_in_node) | yes | - | - |
| `nominal_01_KDFW_18R_w144_nominal` | nominal | Extracted chart (turn_in_distance) | yes | - | - |
| `nominal_01_KDFW_18R_w144_nominal` | nominal | Polished chart (turn_in_node) | yes | - | - |
| `nominal_01_KDFW_18R_w144_nominal` | nominal | Hand-designed chart (turn_in_node) | NO | recovered off-chart (7 flights) | a07f46-1773860929: entry is 9.3 NM from the nearest charted IF (entry_capture_nm=9.0) |
| `nominal_02_KDFW_18R_w242_nominal` | nominal | Free (single solve) | yes | - | - |
| `nominal_02_KDFW_18R_w242_nominal` | nominal | Phase 1 (lam_final=0) | yes | - | - |
| `nominal_02_KDFW_18R_w242_nominal` | nominal | Phase 1 (lam_final=12) | yes | - | - |
| `nominal_02_KDFW_18R_w242_nominal` | nominal | Extracted chart (turn_in_node) | yes | - | - |
| `nominal_02_KDFW_18R_w242_nominal` | nominal | Extracted chart (turn_in_distance) | yes | - | - |
| `nominal_02_KDFW_18R_w242_nominal` | nominal | Polished chart (turn_in_node) | yes | - | - |
| `nominal_02_KDFW_18R_w242_nominal` | nominal | Hand-designed chart (turn_in_node) | NO | recovered off-chart (6 flights) | a21c4c-1778684413: entry is 9.3 NM from the nearest charted IF (entry_capture_nm=9.0) |

## Paired fuel / delay: mutually complete set (ALL policies)

Set size 2/6: 1 nominal, 1 burst (`burst_01_KDFW_18R_w134_burst`, `nominal_00_KDFW_18R_w026_nominal`).

| Policy | n scored | of which burst | Fuel kg / wave (total) | Fuel kg / flight | Mean delay (s) | p90 (s) | p95 (s) | Max (s) | Mean J_ops | Upstream cells | Eff. cells (1/HHI) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| Free (single solve) | 2 | 1 | 1019.1 | 169.9 | 12.4 | 24.2 | 59.9 | 103.2 | 1573.6 | 203 | 94.0 |
| Phase 1 (lam_final=0) | 2 | 1 | 999.1 | 166.5 | 7.0 | 17.9 | 37.2 | 59.1 | 1524.3 | 166 | 77.0 |
| Phase 1 (lam_final=12) | 2 | 1 | 997.3 | 166.2 | 7.5 | 17.9 | 37.2 | 59.1 | 1549.7 | 158 | 75.6 |
| Extracted chart (turn_in_node) | 2 | 1 | 1126.6 | 187.8 | 55.2 | 74.0 | 132.5 | 203.6 | 2063.4 | 143 | 84.1 |
| Extracted chart (turn_in_distance) | 2 | 1 | 1064.0 | 177.3 | 52.8 | 72.3 | 131.7 | 203.6 | 2079.6 | 154 | 80.8 |
| Polished chart (turn_in_node) | 2 | 1 | 1117.3 | 186.2 | 56.6 | 77.1 | 134.2 | 203.6 | 2066.7 | 133 | 80.9 |
| Hand-designed chart (turn_in_node) | 2 | 1 | 1074.7 | 179.1 | 57.8 | 145.8 | 156.0 | 161.1 | 2215.2 | 120 | 55.8 |

Fuel kg / wave is the TOTAL over the wave's flights; per-flight fuel pools the scored flights. Delay is FAF time minus nominal FAF time, pooled over flights. n/a = undefined (no scored wave or no upstream footprint).

## Paired against the free sequencer (each on its own mutual set)

### Phase 1 (lam_final=0) vs Free (single solve) (mutual set of these two policies)

n_scored = 4 (3 nominal, 1 burst): `burst_01_KDFW_18R_w134_burst`, `nominal_00_KDFW_18R_w026_nominal`, `nominal_01_KDFW_18R_w144_nominal`, `nominal_02_KDFW_18R_w242_nominal`

| Policy | n scored | of which burst | Fuel kg / wave (total) | Fuel kg / flight | Mean delay (s) | p90 (s) | p95 (s) | Max (s) | Mean J_ops | Upstream cells | Eff. cells (1/HHI) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| Free (single solve) | 4 | 1 | 1006.6 | 161.1 | 19.0 | 50.7 | 94.9 | 125.1 | 1625.1 | 277 | 118.0 |
| Phase 1 (lam_final=0) | 4 | 1 | 984.9 | 157.6 | 13.5 | 38.8 | 55.6 | 102.6 | 1541.3 | 250 | 98.8 |

### Phase 1 (lam_final=12) vs Free (single solve) (mutual set of these two policies)

n_scored = 4 (3 nominal, 1 burst): `burst_01_KDFW_18R_w134_burst`, `nominal_00_KDFW_18R_w026_nominal`, `nominal_01_KDFW_18R_w144_nominal`, `nominal_02_KDFW_18R_w242_nominal`

| Policy | n scored | of which burst | Fuel kg / wave (total) | Fuel kg / flight | Mean delay (s) | p90 (s) | p95 (s) | Max (s) | Mean J_ops | Upstream cells | Eff. cells (1/HHI) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| Free (single solve) | 4 | 1 | 1006.6 | 161.1 | 19.0 | 50.7 | 94.9 | 125.1 | 1625.1 | 277 | 118.0 |
| Phase 1 (lam_final=12) | 4 | 1 | 983.7 | 157.4 | 12.9 | 34.3 | 54.2 | 102.6 | 1597.1 | 229 | 91.0 |

### Extracted chart (turn_in_node) vs Free (single solve) (mutual set of these two policies)

n_scored = 4 (3 nominal, 1 burst): `burst_01_KDFW_18R_w134_burst`, `nominal_00_KDFW_18R_w026_nominal`, `nominal_01_KDFW_18R_w144_nominal`, `nominal_02_KDFW_18R_w242_nominal`

| Policy | n scored | of which burst | Fuel kg / wave (total) | Fuel kg / flight | Mean delay (s) | p90 (s) | p95 (s) | Max (s) | Mean J_ops | Upstream cells | Eff. cells (1/HHI) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| Free (single solve) | 4 | 1 | 1006.6 | 161.1 | 19.0 | 50.7 | 94.9 | 125.1 | 1625.1 | 277 | 118.0 |
| Extracted chart (turn_in_node) | 4 | 1 | 1076.7 | 172.3 | 49.9 | 74.1 | 131.8 | 203.6 | 2064.7 | 172 | 88.7 |

### Extracted chart (turn_in_distance) vs Free (single solve) (mutual set of these two policies)

n_scored = 4 (3 nominal, 1 burst): `burst_01_KDFW_18R_w134_burst`, `nominal_00_KDFW_18R_w026_nominal`, `nominal_01_KDFW_18R_w144_nominal`, `nominal_02_KDFW_18R_w242_nominal`

| Policy | n scored | of which burst | Fuel kg / wave (total) | Fuel kg / flight | Mean delay (s) | p90 (s) | p95 (s) | Max (s) | Mean J_ops | Upstream cells | Eff. cells (1/HHI) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| Free (single solve) | 4 | 1 | 1006.6 | 161.1 | 19.0 | 50.7 | 94.9 | 125.1 | 1625.1 | 277 | 118.0 |
| Extracted chart (turn_in_distance) | 4 | 1 | 1036.5 | 165.8 | 52.9 | 79.3 | 148.4 | 203.6 | 2132.7 | 195 | 94.7 |

### Polished chart (turn_in_node) vs Free (single solve) (mutual set of these two policies)

n_scored = 4 (3 nominal, 1 burst): `burst_01_KDFW_18R_w134_burst`, `nominal_00_KDFW_18R_w026_nominal`, `nominal_01_KDFW_18R_w144_nominal`, `nominal_02_KDFW_18R_w242_nominal`

| Policy | n scored | of which burst | Fuel kg / wave (total) | Fuel kg / flight | Mean delay (s) | p90 (s) | p95 (s) | Max (s) | Mean J_ops | Upstream cells | Eff. cells (1/HHI) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| Free (single solve) | 4 | 1 | 1006.6 | 161.1 | 19.0 | 50.7 | 94.9 | 125.1 | 1625.1 | 277 | 118.0 |
| Polished chart (turn_in_node) | 4 | 1 | 1078.3 | 172.5 | 52.5 | 79.2 | 133.0 | 203.6 | 2050.6 | 172 | 88.3 |

### Hand-designed chart (turn_in_node) vs Free (single solve) (mutual set of these two policies)

n_scored = 2 (1 nominal, 1 burst): `burst_01_KDFW_18R_w134_burst`, `nominal_00_KDFW_18R_w026_nominal`

| Policy | n scored | of which burst | Fuel kg / wave (total) | Fuel kg / flight | Mean delay (s) | p90 (s) | p95 (s) | Max (s) | Mean J_ops | Upstream cells | Eff. cells (1/HHI) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| Free (single solve) | 2 | 1 | 1019.1 | 169.9 | 12.4 | 24.2 | 59.9 | 103.2 | 1573.6 | 203 | 94.0 |
| Hand-designed chart (turn_in_node) | 2 | 1 | 1074.7 | 179.1 | 57.8 | 145.8 | 156.0 | 161.1 | 2215.2 | 120 | 55.8 |

## Regularization ablation (Phase 1 lam_final 0 vs regularized)

### Phase 1 (lam_final=12) vs Phase 1 (lam_final=0) (mutual set of these two policies)

n_scored = 5 (3 nominal, 2 burst): `burst_01_KDFW_18R_w134_burst`, `burst_02_KDFW_18R_w020_burst`, `nominal_00_KDFW_18R_w026_nominal`, `nominal_01_KDFW_18R_w144_nominal`, `nominal_02_KDFW_18R_w242_nominal`

| Policy | n scored | of which burst | Fuel kg / wave (total) | Fuel kg / flight | Mean delay (s) | p90 (s) | p95 (s) | Max (s) | Mean J_ops | Upstream cells | Eff. cells (1/HHI) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| Phase 1 (lam_final=0) | 5 | 2 | 1033.0 | 161.4 | 24.3 | 73.3 | 103.7 | 166.4 | 1728.9 | 302 | 116.3 |
| Phase 1 (lam_final=12) | 5 | 2 | 1041.4 | 162.7 | 25.8 | 88.7 | 103.7 | 257.5 | 1826.0 | 266 | 102.8 |

Both runs share every other setting. Occupancy-based columns (upstream cells, effective cells) are where regularization should show; J_ops excludes the penalty.

## Phase 1 outer loops

### Phase 1 (lam_final=0)

- lam_final = 0; wall 103.1 s.
- **MM status: `subset`.** MM cohort: 5/6 waves; the final-stage objective and the chart see ONLY this cohort.
- Excluded waves (no feasible solution after retries): `burst_00_KDFW_18R_w012_burst`
- MM objective monotone: True; recomputed from unrounded trace: True.
- MM updates accepted over all MM iterations: 1.
- MM objective trace (first, last of 3): 1781.7982 -> 1728.8664 (full unrounded trace in summary.json).

| Iter | Stage | Eval | Feas | Infeas | Updates | Mean J_ops | Penalty | Penalty excess | Total obj. | Rel dRho | Motifs | Excluded | Failed/retained |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| 0 | explore_A | 4 | 3 | 1 | 3 | 1732.3 | 0.0 | 0.0 | 1732.3 | 1.0000 | 13 | 0 | 0 |
| 1 | explore_B | 5 | 3 | 2 | 3 | 1676.1 | 0.0 | 0.0 | 1676.1 | 0.1060 | 18 | 0 | 0 |
| 2 | explore_B | 5 | 4 | 1 | 4 | 1930.8 | 0.0 | 0.0 | 1930.8 | 0.1491 | 21 | 0 | 0 |
| 3 | explore_B | 6 | 5 | 1 | 5 | 1781.8 | 0.0 | 0.0 | 1781.8 | 0.1013 | 24 | 0 | 0 |
| 4 | mm | 5 | 5 | 0 | 1 | 1728.9 | 0.0 | 0.0 | 1728.9 | 0.1672 | 29 | 1 | 0 |
| 5 | mm | 5 | 5 | 0 | 0 | 1728.9 | 0.0 | 0.0 | 1728.9 | 0.0000 | 29 | 1 | 1 |

`Penalty excess` is the penalty minus the empty-grid constant and is the number comparable with J_ops; the raw penalty is dominated by that constant.

### Phase 1 (lam_final=12)

- lam_final = 12; wall 97.2 s.
- **MM status: `subset`.** MM cohort: 5/6 waves; the final-stage objective and the chart see ONLY this cohort.
- Excluded waves (no feasible solution after retries): `burst_00_KDFW_18R_w012_burst`
- MM objective monotone: True; recomputed from unrounded trace: True.
- MM updates accepted over all MM iterations: 0 (descent held vacuously: nothing moved).
- MM objective trace (first, last of 2): 52594.8655 -> 52594.8655 (full unrounded trace in summary.json).

| Iter | Stage | Eval | Feas | Infeas | Updates | Mean J_ops | Penalty | Penalty excess | Total obj. | Rel dRho | Motifs | Excluded | Failed/retained |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| 0 | explore_A | 4 | 3 | 1 | 3 | 1732.3 | 0.0 | 0.0 | 1732.3 | 1.0000 | 13 | 0 | 0 |
| 1 | explore_B | 5 | 4 | 1 | 4 | 1959.2 | 34471.7 | 1130.5 | 36430.9 | 0.1680 | 21 | 0 | 0 |
| 2 | explore_B | 5 | 4 | 1 | 4 | 1950.8 | 55437.2 | 2063.0 | 57388.0 | 0.1287 | 22 | 0 | 0 |
| 3 | explore_B | 6 | 5 | 1 | 5 | 1860.2 | 50923.3 | 2624.3 | 52783.5 | 0.0987 | 30 | 0 | 0 |
| 4 | mm | 5 | 5 | 0 | 0 | 1826.0 | 50768.9 | 2469.8 | 52594.9 | 0.0000 | 30 | 1 | 0 |

`Penalty excess` is the penalty minus the empty-grid constant and is the number comparable with J_ops; the raw penalty is dominated by that constant.

## Charts

### Extracted chart

| Branch | Stream | Support (flights) | Transition support | Turn support | Max dev. (NM) | Nodes | Source waves |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `NW_B0` | NW | 13 | 0.48 | 0.33 | 8.3 | 4 | DFW_18R_w134, DFW_18R_w020, DFW_18R_w026 ... |
| `NW_B1` | NW | 2 | 0.34 | 0.24 | 4.4 | 4 | DFW_18R_w144, DFW_18R_w242 |
| `NW_B3` | NW | 1 | 0.64 | 0.54 | 0.3 | 5 | DFW_18R_w144 |
| `SW_B0` | SW | 11 | 0.83 | 0.81 | 2.4 | 8 | DFW_18R_w134, DFW_18R_w020, DFW_18R_w026 ... |
| `SW_B1` | SW | 4 | 0.67 | 0.47 | 1.8 | 7 | DFW_18R_w020, DFW_18R_w026, DFW_18R_w144 |

Geometry/fit validation (9 entries):
- NW_B0: fit below thresholds after retries (max_dev=8.31 NM, edge_support=0.48, turn_support=0.33)
- NW_B1: fit below thresholds after retries (max_dev=4.36 NM, edge_support=0.34, turn_support=0.24)
- SW_B1: fit below thresholds after retries (max_dev=1.78 NM, edge_support=0.67, turn_support=0.47)
- crossing_altitude: NW_B0: NW_B0 x NW_B3 cross at (-21.6, -28.4) NM with 648 ft separation < 1000 ft (NW_B3 at 10802 ft, NW_B0 at 11450 ft)
- crossing_altitude: NW_B0: NW_B0 x NW_B3 cross at (-14.5, -5.2) NM with 529 ft separation < 1000 ft (NW_B3 at 6742 ft, NW_B0 at 6213 ft)
- crossing_altitude: NW_B0: NW_B0 x SW_B1 cross at (-13.0, -4.3) NM with 617 ft separation < 1000 ft (SW_B1 at 6450 ft, NW_B0 at 5833 ft)
- crossing_altitude: NW_B1: NW_B1 x NW_B3 cross at (-14.5, -5.2) NM with 737 ft separation < 1000 ft (NW_B3 at 6742 ft, NW_B1 at 7479 ft)
- crossing_altitude: NW_B1: NW_B1 x SW_B1 cross at (-13.0, -4.3) NM with 577 ft separation < 1000 ft (SW_B1 at 6450 ft, NW_B1 at 7027 ft)
- crossing_altitude: SW_B0: SW_B0 x SW_B1 cross at (20.4, -25.4) NM with 8 ft separation < 1000 ft (SW_B1 at 15011 ft, SW_B0 at 15003 ft)

Unassigned flights (cluster beyond the branch cap): none

### Replay-gated pruning log

- `NW_B2` (NW, support=1): pruned=True; worst per-wave cost change +7.6%; pruned: all 5 affected wave(s) replay feasibly; worst per-wave ops cost change +7.6%
    - replay `burst_01_KDFW_18R_w134_burst`: baseline_ok=True (J_ops 1676.3), reduced_ok=True (J_ops 1760.9)
    - replay `burst_02_KDFW_18R_w020_burst`: baseline_ok=True (J_ops 2706.1), reduced_ok=True (J_ops 2879.8)
    - replay `nominal_00_KDFW_18R_w026_nominal`: baseline_ok=True (J_ops 2199.6), reduced_ok=True (J_ops 2365.9)
    - replay `nominal_01_KDFW_18R_w144_nominal`: baseline_ok=True (J_ops 2357.5), reduced_ok=True (J_ops 2488.6)
    - replay `nominal_02_KDFW_18R_w242_nominal`: baseline_ok=True (J_ops 1766.2), reduced_ok=True (J_ops 1643.4)
- `NW_B3` (NW, support=1): pruned=False; worst per-wave cost change +18.3%; kept: replay degraded ops cost by +18.3% (wave nominal_02_KDFW_18R_w242_nominal)
    - replay `burst_01_KDFW_18R_w134_burst`: baseline_ok=True (J_ops 1760.9), reduced_ok=True (J_ops 1844.5)
    - replay `burst_02_KDFW_18R_w020_burst`: baseline_ok=True (J_ops 2879.8), reduced_ok=True (J_ops 2922.3)
    - replay `nominal_00_KDFW_18R_w026_nominal`: baseline_ok=True (J_ops 2365.9), reduced_ok=True (J_ops 2684.5)
    - replay `nominal_01_KDFW_18R_w144_nominal`: baseline_ok=True (J_ops 2488.6), reduced_ok=True (J_ops 2561.8)
    - replay `nominal_02_KDFW_18R_w242_nominal`: baseline_ok=True (J_ops 1643.4), reduced_ok=True (J_ops 1943.6)
- `NW_B1` (NW, support=2): pruned=False; worst per-wave cost change n/a; kept: removing branch causes chart-only wave infeasibility
    - replay `nominal_01_KDFW_18R_w144_nominal`: baseline_ok=True (J_ops 2488.6), reduced_ok=False (J_ops n/a)
    - replay `nominal_02_KDFW_18R_w242_nominal`: baseline_ok=True (J_ops 1643.4), reduced_ok=False (J_ops n/a)

### Polish (12 evals max, step 1.5 NM, scored on the whole bank)

- Improvements 2 in 12 evals; candidates rejected for new geometry violations: 4.
- Complete waves 5 -> 5; initial set ['burst_01_KDFW_18R_w134_burst', 'burst_02_KDFW_18R_w020_burst', 'nominal_00_KDFW_18R_w026_nominal', 'nominal_01_KDFW_18R_w144_nominal', 'nominal_02_KDFW_18R_w242_nominal'], final set ['burst_01_KDFW_18R_w134_burst', 'burst_02_KDFW_18R_w020_burst', 'nominal_00_KDFW_18R_w026_nominal', 'nominal_01_KDFW_18R_w144_nominal', 'nominal_02_KDFW_18R_w242_nominal'].
- Mean J_ops over complete waves 2227.7 -> 2218.3 (the sets can differ, compare only when equal).

### Polished chart

| Branch | Stream | Support (flights) | Transition support | Turn support | Max dev. (NM) | Nodes | Source waves |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `NW_B0` | NW | 13 | 0.48 | 0.33 | 8.3 | 4 | DFW_18R_w134, DFW_18R_w020, DFW_18R_w026 ... |
| `NW_B1` | NW | 2 | 0.34 | 0.24 | 4.4 | 4 | DFW_18R_w144, DFW_18R_w242 |
| `NW_B3` | NW | 1 | 0.64 | 0.54 | 0.3 | 5 | DFW_18R_w144 |
| `SW_B0` | SW | 11 | 0.83 | 0.81 | 2.4 | 8 | DFW_18R_w134, DFW_18R_w020, DFW_18R_w026 ... |
| `SW_B1` | SW | 4 | 0.67 | 0.47 | 1.8 | 7 | DFW_18R_w020, DFW_18R_w026, DFW_18R_w144 |

Geometry/fit validation (9 entries):
- NW_B0: fit below thresholds after retries (max_dev=8.31 NM, edge_support=0.48, turn_support=0.33)
- NW_B1: fit below thresholds after retries (max_dev=4.36 NM, edge_support=0.34, turn_support=0.24)
- SW_B1: fit below thresholds after retries (max_dev=1.78 NM, edge_support=0.67, turn_support=0.47)
- crossing_altitude: NW_B0: NW_B0 x NW_B3 cross at (-21.6, -28.4) NM with 648 ft separation < 1000 ft (NW_B3 at 10802 ft, NW_B0 at 11450 ft)
- crossing_altitude: NW_B0: NW_B0 x NW_B3 cross at (-14.5, -5.2) NM with 529 ft separation < 1000 ft (NW_B3 at 6742 ft, NW_B0 at 6213 ft)
- crossing_altitude: NW_B0: NW_B0 x SW_B1 cross at (-13.0, -4.3) NM with 617 ft separation < 1000 ft (SW_B1 at 6450 ft, NW_B0 at 5833 ft)
- crossing_altitude: NW_B1: NW_B1 x NW_B3 cross at (-14.5, -5.2) NM with 737 ft separation < 1000 ft (NW_B3 at 6742 ft, NW_B1 at 7479 ft)
- crossing_altitude: NW_B1: NW_B1 x SW_B1 cross at (-13.0, -4.3) NM with 577 ft separation < 1000 ft (SW_B1 at 6450 ft, NW_B1 at 7027 ft)
- crossing_altitude: SW_B0: SW_B0 x SW_B1 cross at (20.4, -25.4) NM with 8 ft separation < 1000 ft (SW_B1 at 15011 ft, SW_B0 at 15003 ft)

Unassigned flights (cluster beyond the branch cap): none

### Hand-designed chart

| Branch | Stream | Support (flights) | Transition support | Turn support | Max dev. (NM) | Nodes | Source waves |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `NW_NOM` | NW | 1 | n/a | n/a | n/a | 4 |  |
| `NW_EXT` | NW | 1 | n/a | n/a | n/a | 5 |  |
| `SW_NOM` | SW | 1 | n/a | n/a | n/a | 5 |  |
| `SW_EXT` | SW | 1 | n/a | n/a | n/a | 5 |  |

Geometry/fit validation (2 entries):
- crossing_altitude: NW_NOM: NW_NOM x SW_NOM cross at (-15.3, -14.2) NM but an altitude profile is missing
- crossing_altitude: NW_NOM: NW_NOM x SW_EXT cross at (-16.9, -18.0) NM but an altitude profile is missing

Unassigned flights (cluster beyond the branch cap): none

The hand chart has no extraction or pruning log. See exp05 for its per-branch lever survival.

## Timings (s)

free_sequencer_s=17.5, phase1_lam0_s=103.1, phase1_regularized_s=97.2, extract_s=19.4, polish_s=54.4, chart_replays_s=52.4

