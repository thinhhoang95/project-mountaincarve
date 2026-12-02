# Experiment 2: Rung 4: KDFW North Dual Parallels (36L + 35C, all 4 entries)

- **Runways**: 36L, 35C (independent parallel final waiver: `0.71` NM; KDFW FAA >= 0.71 NM rule active)
- **Entry points**: NW, SW, NE, SE (all 4 active in every wave)
- **Waves**: 14 train (7N + 7B), 16 disjoint held-out (8N + 8B), 8-8 flights/wave.
- **Config**: explore_iters=10, mm_iters=6, lam_final=12.0, cell_nm=2.0, beam=2, n_candidates=44, top_k=5, seed=0.
- **Phase 1+2 wall time**: 665.8 s; MM status: `full_bank`, monotone: **True**.
- **Monitor dir**: `monitor/north_dual/`

## 1. Flow Coverage (Train vs Held-Out)

| Stream | Train Flights | Held-Out Flights | Extracted Branches |
| :--- | :---: | :---: | :---: |
| `NE_35C` | 28 | 36 | 4 |
| `NE_36L` | 3 | 1 | 1 |
| `NW_35C` | 4 | 5 | 1 |
| `NW_36L` | 25 | 33 | 4 |
| `SE_35C` | 27 | 20 | 2 |
| `SE_36L` | 1 | 2 | 1 |
| `SW_35C` | 1 | 1 | 1 |
| `SW_36L` | 23 | 30 | 2 |

## 2. Incomplete / Infeasible Waves & Off-Chart Interventions (Reported Separately)

- **Phase 1 train feasible**: 14/14 (excluded from MM cohort: none; off-chart: 0).
- **In-sample chart-only complete**: Raw 10/14 (incomplete=4, off-chart=0), Deconflicted 10/14 (incomplete=4, off-chart=0).
- **Held-out chart-only complete**:
  - Raw extracted: **13/16** (8/8 N, 5/8 B; incomplete=3, off-chart=0)
  - Deconflicted extracted: **12/16** (7/8 N, 5/8 B; incomplete=4, off-chart=0)
  - Hand-designed baseline: **14/16** (8/8 N, 6/8 B; incomplete=2, off-chart=0)

## 3. Operational Quality on Held-Out Test Set (Completed Waves Only)

| Policy | Complete | Mean Fuel/Wave (kg) | Mean Fuel/Flight (kg) | Mean Delay (s) | P95 Delay (s) | Mean `J_ops` | In-Wave Crossings/Wave |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| Extracted (Raw) | 13/16 | 1080.6 | 135.1 | 83.3 | 318.4 | 2396.5 | 7.9 |
| Extracted (Deconflicted) | 12/16 | 1179.9 | 147.5 | 98.0 | 305.0 | 2672.3 | 7.9 |
| Hand-Designed Baseline | 14/16 | 1536.8 | 192.1 | 169.8 | 423.9 | 4151.2 | 14.4 |

## 4. Extracted Chart Structure & Validation

- **Branches**: 16 (singletons=5, unassigned source flights=0)
- **Crossing altitude violations**: Raw 38 -> Deconflicted **13** (altitude-constrained waypoints added: 26)

| Branch | Entry | Runway | Support | Legs | Edge Sup | Turn Sup | Max Dev (NM) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `NE_35C_B0` | NE | 35C | 19 | 6 | 0.94 | 0.83 | 0.98 |
| `NE_35C_B1` | NE | 35C | 5 | 6 | 0.89 | 0.92 | 0.97 |
| `NE_36L_B0` | NE | 36L | 3 | 4 | 0.91 | 0.88 | 1.03 |
| `NW_35C_B0` | NW | 35C | 4 | 4 | 0.97 | 0.91 | 1.89 |
| `NW_36L_B0` | NW | 36L | 15 | 5 | 0.85 | 0.80 | 0.98 |
| `NW_36L_B1` | NW | 36L | 5 | 5 | 0.89 | 0.77 | 1.04 |
| `NW_36L_B2` | NW | 36L | 2 | 6 | 0.80 | 0.69 | 1.98 |
| `NW_36L_B3` | NW | 36L | 2 | 5 | 0.92 | 0.86 | 1.26 |
| `SE_35C_B0` | SE | 35C | 25 | 4 | 0.96 | 0.88 | 0.85 |
| `SE_35C_B1` | SE | 35C | 1 | 4 | 0.72 | 0.62 | 3.16 |
| `SE_36L_B0` | SE | 36L | 1 | 4 | 0.92 | 0.84 | 2.33 |
| `SW_35C_B0` | SW | 35C | 1 | 4 | 0.76 | 0.71 | 0.55 |
| `SW_36L_B0` | SW | 36L | 18 | 3 | 0.70 | 0.59 | 0.43 |
| `SW_36L_B1` | SW | 36L | 5 | 7 | 0.83 | 0.75 | 1.38 |
| `NE_35C_B4` | NE | 35C | 1 | 4 | 0.85 | 0.52 | 1.22 |
| `NE_35C_B5` | NE | 35C | 1 | 6 | 0.84 | 0.61 | 1.03 |

### Held-Out Incomplete Waves (Deconflicted Chart)

- `test_burst_01_KDFW_36L_35C_w042_burst`: beam emptied at step 7/8: a81166-1768440663: placing it leaves a later flight without a legal slot; no compatible assignment among the verified chart levers; missing 8 flights
- `test_burst_02_KDFW_36L_35C_w029_burst`: a34e6a-1768427963: entry is 14.6 NM from the nearest charted IF (entry_capture_nm=10.0); missing 8 flights
- `test_burst_05_KDFW_36L_35C_w066_burst`: beam emptied at step 7/8: a32851-1771433686: no lever fits after 1041s (4D sep conflict with a51002-1771433597 (dh=2.00NM < 3.0NM, dv=923ft)); no compatible assignment among the verified chart levers; missing 8 flights
- `test_nom_05_KDFW_36L_35C_w020_nominal`: beam emptied at step 4/8: a3a086-1768417418: placing it leaves a later flight without a legal slot; no compatible assignment among the verified chart levers; missing 8 flights

## 5. Phase 1 Convergence History

| Iter | Stage | Eval | Feas | Infeas | Updates | Mean `J_ops` | Penalty Excess | Total Obj | Rel dRho |
| :---: | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| 0 | explore_A | 14 | 14 | 0 | 14 | 2260.2 | 0.0 | 2260.2 | 1.0000 |
| 1 | explore_A | 6 | 6 | 0 | 6 | 2087.2 | 0.0 | 2087.2 | 0.2099 |
| 2 | explore_B | 7 | 7 | 0 | 5 | 2146.1 | 511.0 | 7543.6 | 0.1412 |
| 3 | explore_B | 8 | 8 | 0 | 7 | 2059.8 | 985.4 | 12177.6 | 0.1182 |
| 4 | explore_B | 9 | 9 | 0 | 8 | 2166.8 | 1443.9 | 16367.2 | 0.1133 |
| 5 | explore_B | 10 | 10 | 0 | 6 | 2168.4 | 1878.9 | 19790.9 | 0.0904 |
| 6 | explore_B | 11 | 11 | 0 | 9 | 2167.3 | 2299.3 | 22488.9 | 0.1039 |
| 7 | explore_B | 12 | 12 | 0 | 9 | 2145.0 | 2711.6 | 24266.6 | 0.0999 |
| 8 | explore_B | 13 | 13 | 0 | 9 | 2170.0 | 3094.1 | 24724.9 | 0.0791 |
| 9 | explore_B | 14 | 14 | 0 | 8 | 2161.9 | 3554.5 | 22546.0 | 0.0608 |
| 10 | mm | 14 | 14 | 0 | 14 | 2188.2 | 3307.8 | 22325.5 | 0.1189 |
| 11 | mm | 14 | 14 | 0 | 9 | 2183.8 | 3271.6 | 22284.9 | 0.0537 |
| 12 | mm | 14 | 14 | 0 | 10 | 2185.0 | 3241.1 | 22255.6 | 0.0461 |
| 13 | mm | 14 | 14 | 0 | 5 | 2190.0 | 3216.7 | 22236.3 | 0.0314 |
| 14 | mm | 14 | 14 | 0 | 5 | 2191.8 | 3200.5 | 22221.8 | 0.0330 |
| 15 | mm | 14 | 14 | 0 | 3 | 2182.6 | 3166.1 | 22178.3 | 0.0531 |
