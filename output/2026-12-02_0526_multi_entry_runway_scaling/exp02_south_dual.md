# Experiment 2: Rung 2: KDFW South Dual Parallels (18R + 17C, all 4 entries)

- **Runways**: 18R, 17C (independent parallel final waiver: `0.71` NM; KDFW FAA >= 0.71 NM rule active)
- **Entry points**: NW, SW, NE, SE (all 4 active in every wave)
- **Waves**: 10 train (5N + 5B), 12 disjoint held-out (8N + 8B), 8-8 flights/wave.
- **Config**: explore_iters=10, mm_iters=6, lam_final=12.0, cell_nm=2.0, beam=2, n_candidates=44, top_k=5, seed=0.
- **Phase 1+2 wall time**: 602.0 s; MM status: `full_bank`, monotone: **True**.
- **Monitor dir**: `monitor/south_dual/`

## 1. Flow Coverage (Train vs Held-Out)

| Stream | Train Flights | Held-Out Flights | Extracted Branches |
| :--- | :---: | :---: | :---: |
| `NE_17C` | 22 | 23 | 4 |
| `NE_18R` | 0 | 2 | 0 |
| `NW_17C` | 2 | 0 | 1 |
| `NW_18R` | 22 | 23 | 4 |
| `SE_17C` | 18 | 29 | 3 |
| `SE_18R` | 1 | 2 | 1 |
| `SW_17C` | 1 | 1 | 1 |
| `SW_18R` | 14 | 16 | 1 |

## 2. Incomplete / Infeasible Waves & Off-Chart Interventions (Reported Separately)

- **Phase 1 train feasible**: 10/10 (excluded from MM cohort: none; off-chart: 0).
- **In-sample chart-only complete**: Raw 9/10 (incomplete=1, off-chart=0), Deconflicted 10/10 (incomplete=0, off-chart=0).
- **Held-out chart-only complete**:
  - Raw extracted: **4/12** (1/6 N, 3/6 B; incomplete=8, off-chart=0)
  - Deconflicted extracted: **4/12** (1/6 N, 3/6 B; incomplete=8, off-chart=0)
  - Hand-designed baseline: **0/12** (0/6 N, 0/6 B; incomplete=12, off-chart=0)

## 3. Operational Quality on Held-Out Test Set (Completed Waves Only)

| Policy | Complete | Mean Fuel/Wave (kg) | Mean Fuel/Flight (kg) | Mean Delay (s) | P95 Delay (s) | Mean `J_ops` | In-Wave Crossings/Wave |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| Extracted (Raw) | 4/12 | 1121.8 | 140.2 | 94.4 | 223.5 | 2564.4 | 7.8 |
| Extracted (Deconflicted) | 4/12 | 1176.9 | 147.1 | 108.9 | 284.1 | 2743.4 | 6.5 |
| Hand-Designed Baseline | 0/12 | n/a | n/a | n/a | n/a | n/a | n/a |

## 4. Extracted Chart Structure & Validation

- **Branches**: 15 (singletons=8, unassigned source flights=0)
- **Crossing altitude violations**: Raw 28 -> Deconflicted **13** (altitude-constrained waypoints added: 17)

| Branch | Entry | Runway | Support | Legs | Edge Sup | Turn Sup | Max Dev (NM) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `NE_17C_B0` | NE | 17C | 15 | 5 | 0.96 | 0.92 | 0.37 |
| `NE_17C_B1` | NE | 17C | 5 | 4 | 0.91 | 0.79 | 0.40 |
| `NE_17C_B2` | NE | 17C | 1 | 4 | 0.74 | 0.36 | 1.71 |
| `NE_17C_B3` | NE | 17C | 1 | 6 | 0.63 | 0.29 | 3.08 |
| `NW_17C_B0` | NW | 17C | 2 | 3 | 0.88 | 0.75 | 0.41 |
| `NW_18R_B0` | NW | 18R | 14 | 3 | 0.92 | 0.79 | 0.44 |
| `NW_18R_B1` | NW | 18R | 3 | 3 | 0.72 | 0.62 | 1.58 |
| `NW_18R_B2` | NW | 18R | 1 | 5 | 0.84 | 0.54 | 0.85 |
| `SE_17C_B0` | SE | 17C | 16 | 5 | 0.90 | 0.81 | 1.00 |
| `SE_17C_B1` | SE | 17C | 1 | 5 | 0.79 | 0.74 | 1.08 |
| `SE_17C_B2` | SE | 17C | 1 | 5 | 0.82 | 0.50 | 0.77 |
| `SE_18R_B0` | SE | 18R | 1 | 6 | 0.79 | 0.70 | 1.01 |
| `SW_17C_B0` | SW | 17C | 1 | 3 | 0.91 | 0.77 | 0.96 |
| `SW_18R_B0` | SW | 18R | 13 | 6 | 0.91 | 0.76 | 1.00 |
| `NW_18R_B5` | NW | 18R | 1 | 6 | 0.71 | 0.41 | 0.81 |

### Held-Out Incomplete Waves (Deconflicted Chart)

- `test_burst_00_KDFW_18R_17C_w044_burst`: a26f01-1762990059: no valid on-chart lever (25 simulated, 0 reached the gate); missing 8 flights
- `test_burst_01_KDFW_18R_17C_w004_burst`: beam emptied at step 5/8: a06f8a-1762951532: placing it leaves a later flight without a legal slot; no compatible assignment among the verified chart levers; missing 8 flights
- `test_burst_04_KDFW_18R_17C_w017_burst`: adeddd-1762966111: entry is 6.8 NM from the nearest charted IF (entry_capture_nm=6.0); missing 8 flights
- `test_nom_00_KDFW_18R_17C_w105_burst`: abfe12-1765975064: entry is 7.8 NM from the nearest charted IF (entry_capture_nm=6.0); missing 8 flights
- `test_nom_01_KDFW_18R_17C_w117_nominal`: a9bf27-1765990882: no valid on-chart lever (30 simulated, 0 reached the gate); missing 8 flights
- `test_nom_02_KDFW_18R_17C_w097_nominal`: a5ac3b-1763599749: chart has no branch for entry fix NE; missing 8 flights
- `test_nom_04_KDFW_18R_17C_w067_nominal`: ac8e1d-1763574567: chart has no branch for entry fix NE; missing 8 flights
- `test_nom_05_KDFW_18R_17C_w098_nominal`: a0cc06-1763600750: entry is 6.5 NM from the nearest charted IF (entry_capture_nm=6.0); missing 8 flights

## 5. Phase 1 Convergence History

| Iter | Stage | Eval | Feas | Infeas | Updates | Mean `J_ops` | Penalty Excess | Total Obj | Rel dRho |
| :---: | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| 0 | explore_A | 10 | 10 | 0 | 10 | 2106.9 | 0.0 | 2106.9 | 1.0000 |
| 1 | explore_A | 6 | 6 | 0 | 4 | 2103.5 | 0.0 | 2103.5 | 0.1720 |
| 2 | explore_B | 6 | 6 | 0 | 5 | 2061.5 | 504.1 | 7452.2 | 0.1507 |
| 3 | explore_B | 7 | 7 | 0 | 4 | 2118.6 | 978.8 | 12229.8 | 0.1016 |
| 4 | explore_B | 8 | 8 | 0 | 5 | 2005.3 | 1424.8 | 16186.6 | 0.0968 |
| 5 | explore_B | 8 | 8 | 0 | 5 | 1974.2 | 1848.2 | 19566.1 | 0.1065 |
| 6 | explore_B | 8 | 8 | 0 | 4 | 1950.7 | 2255.9 | 22228.8 | 0.0922 |
| 7 | explore_B | 9 | 9 | 0 | 5 | 1974.8 | 2653.6 | 24038.3 | 0.1041 |
| 8 | explore_B | 10 | 10 | 0 | 5 | 1970.7 | 3019.6 | 24451.2 | 0.0828 |
| 9 | explore_B | 10 | 10 | 0 | 7 | 1981.9 | 3403.8 | 22215.2 | 0.0781 |
| 10 | mm | 10 | 10 | 0 | 6 | 1990.2 | 3174.1 | 21993.9 | 0.0505 |
| 11 | mm | 10 | 10 | 0 | 7 | 1980.3 | 3141.8 | 21951.7 | 0.0550 |
| 12 | mm | 10 | 10 | 0 | 3 | 1978.4 | 3134.0 | 21941.9 | 0.0192 |
| 13 | mm | 10 | 10 | 0 | 3 | 1980.1 | 3130.5 | 21940.1 | 0.0121 |
| 14 | mm | 10 | 10 | 0 | 3 | 1977.6 | 3126.7 | 21933.9 | 0.0160 |
| 15 | mm | 10 | 10 | 0 | 3 | 1975.3 | 3127.5 | 21932.4 | 0.0042 |
