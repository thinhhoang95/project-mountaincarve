# Experiment 3: Rung 5: KDFW North Triple Parallels (36L + 35C + 35R, all 4 entries)

- **Runways**: 36L, 35C, 35R (independent parallel final waiver: `0.71` NM; KDFW FAA >= 0.71 NM rule active)
- **Entry points**: NW, SW, NE, SE (all 4 active in every wave)
- **Waves**: 14 train (7N + 7B), 16 disjoint held-out (8N + 8B), 10-10 flights/wave.
- **Config**: explore_iters=10, mm_iters=6, lam_final=12.0, cell_nm=2.0, beam=2, n_candidates=44, top_k=5, seed=0.
- **Phase 1+2 wall time**: 1519.2 s; MM status: `full_bank`, monotone: **True**.
- **Monitor dir**: `monitor/north_triple/`

## 1. Flow Coverage (Train vs Held-Out)

| Stream | Train Flights | Held-Out Flights | Extracted Branches |
| :--- | :---: | :---: | :---: |
| `NE_35C` | 35 | 38 | 4 |
| `NE_35R` | 2 | 6 | 2 |
| `NE_36L` | 0 | 1 | 0 |
| `NW_35C` | 8 | 12 | 1 |
| `NW_36L` | 38 | 23 | 4 |
| `SE_35C` | 7 | 10 | 1 |
| `SE_35R` | 21 | 29 | 4 |
| `SE_36L` | 0 | 2 | 0 |
| `SW_35C` | 1 | 1 | 1 |
| `SW_36L` | 28 | 38 | 4 |

## 2. Incomplete / Infeasible Waves & Off-Chart Interventions (Reported Separately)

- **Phase 1 train feasible**: 14/14 (excluded from MM cohort: none; off-chart: 0).
- **In-sample chart-only complete**: Raw 13/14 (incomplete=1, off-chart=0), Deconflicted 14/14 (incomplete=0, off-chart=0).
- **Held-out chart-only complete**:
  - Raw extracted: **11/16** (6/8 N, 5/8 B; incomplete=5, off-chart=0)
  - Deconflicted extracted: **13/16** (6/8 N, 7/8 B; incomplete=3, off-chart=0)
  - Hand-designed baseline: **12/16** (5/8 N, 7/8 B; incomplete=4, off-chart=0)

## 3. Operational Quality on Held-Out Test Set (Completed Waves Only)

| Policy | Complete | Mean Fuel/Wave (kg) | Mean Fuel/Flight (kg) | Mean Delay (s) | P95 Delay (s) | Mean `J_ops` | In-Wave Crossings/Wave |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| Extracted (Raw) | 11/16 | 1549.1 | 154.9 | 137.6 | 363.1 | 4117.9 | 12.6 |
| Extracted (Deconflicted) | 13/16 | 1616.5 | 161.6 | 124.5 | 363.8 | 3819.6 | 8.4 |
| Hand-Designed Baseline | 12/16 | 1772.3 | 177.2 | 182.4 | 493.5 | 5341.6 | 20.8 |

## 4. Extracted Chart Structure & Validation

- **Branches**: 21 (singletons=8, unassigned source flights=0)
- **Crossing altitude violations**: Raw 74 -> Deconflicted **37** (altitude-constrained waypoints added: 34)

| Branch | Entry | Runway | Support | Legs | Edge Sup | Turn Sup | Max Dev (NM) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `NE_35C_B0` | NE | 35C | 25 | 5 | 0.97 | 0.91 | 0.90 |
| `NE_35C_B1` | NE | 35C | 5 | 5 | 0.85 | 0.59 | 2.45 |
| `NE_35C_B2` | NE | 35C | 2 | 4 | 0.87 | 0.77 | 2.78 |
| `NE_35R_B0` | NE | 35R | 1 | 5 | 0.82 | 0.57 | 0.88 |
| `NE_35R_B1` | NE | 35R | 1 | 4 | 0.97 | 1.00 | 3.60 |
| `NW_35C_B0` | NW | 35C | 7 | 5 | 0.91 | 0.88 | 0.82 |
| `NW_36L_B0` | NW | 36L | 18 | 5 | 0.82 | 0.80 | 0.98 |
| `NW_36L_B1` | NW | 36L | 9 | 5 | 0.91 | 0.68 | 0.89 |
| `NW_36L_B3` | NW | 36L | 3 | 8 | 0.86 | 0.74 | 2.04 |
| `SE_35C_B0` | SE | 35C | 6 | 4 | 0.96 | 0.94 | 0.33 |
| `SE_35R_B0` | SE | 35R | 15 | 4 | 1.00 | 1.00 | 0.38 |
| `SE_35R_B1` | SE | 35R | 2 | 4 | 0.80 | 0.79 | 2.17 |
| `SE_35R_B2` | SE | 35R | 1 | 5 | 0.96 | 0.80 | 0.29 |
| `SW_35C_B0` | SW | 35C | 1 | 3 | 0.77 | 0.68 | 0.25 |
| `SW_36L_B0` | SW | 36L | 17 | 3 | 0.80 | 0.67 | 0.52 |
| `SW_36L_B1` | SW | 36L | 2 | 7 | 0.97 | 0.70 | 0.36 |
| `SW_36L_B2` | SW | 36L | 2 | 7 | 0.69 | 0.38 | 0.71 |
| `NE_35C_B4` | NE | 35C | 1 | 5 | 0.86 | 0.70 | 0.82 |
| `NW_36L_B5` | NW | 36L | 1 | 5 | 0.74 | 0.50 | 1.04 |
| `SE_35R_B4` | SE | 35R | 1 | 4 | 0.79 | 0.72 | 2.87 |
| `SW_36L_B8` | SW | 36L | 1 | 4 | 0.91 | 0.75 | 2.96 |

### Held-Out Incomplete Waves (Deconflicted Chart)

- `test_burst_01_KDFW_36L_35C_35R_w044_burst`: a67050-1771426492: chart has no branch for entry fix SE; missing 10 flights
- `test_nom_06_KDFW_36L_35C_35R_w023_nominal`: a353c6-1768426781: chart has no branch for entry fix NE; missing 10 flights
- `test_nom_07_KDFW_36L_35C_35R_w041_nominal`: a36636-1771424874: chart has no branch for entry fix SE; missing 10 flights

## 5. Phase 1 Convergence History

| Iter | Stage | Eval | Feas | Infeas | Updates | Mean `J_ops` | Penalty Excess | Total Obj | Rel dRho |
| :---: | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| 0 | explore_A | 14 | 14 | 0 | 14 | 3706.3 | 0.0 | 3706.3 | 1.0000 |
| 1 | explore_A | 6 | 6 | 0 | 6 | 3540.5 | 0.0 | 3540.5 | 0.1826 |
| 2 | explore_B | 7 | 7 | 0 | 3 | 3675.1 | 685.5 | 9247.1 | 0.1099 |
| 3 | explore_B | 8 | 8 | 0 | 4 | 3706.0 | 1325.5 | 14163.9 | 0.0967 |
| 4 | explore_B | 9 | 9 | 0 | 5 | 3719.1 | 1935.0 | 18410.6 | 0.1002 |
| 5 | explore_B | 10 | 10 | 0 | 5 | 3675.4 | 2514.6 | 21933.7 | 0.0836 |
| 6 | explore_B | 11 | 11 | 0 | 4 | 3698.3 | 3088.1 | 24808.6 | 0.0792 |
| 7 | explore_B | 12 | 12 | 0 | 10 | 3650.4 | 3665.1 | 26725.5 | 0.0773 |
| 8 | explore_B | 13 | 13 | 0 | 10 | 3586.9 | 4237.7 | 27285.5 | 0.0866 |
| 9 | explore_B | 14 | 14 | 0 | 12 | 3516.6 | 4906.0 | 25252.2 | 0.0922 |
| 10 | mm | 14 | 14 | 0 | 7 | 3516.0 | 4557.5 | 24903.0 | 0.0592 |
| 11 | mm | 14 | 14 | 0 | 9 | 3519.4 | 4524.5 | 24873.4 | 0.0375 |
| 12 | mm | 14 | 14 | 0 | 2 | 3520.4 | 4522.9 | 24872.8 | 0.0029 |
| 13 | mm | 14 | 14 | 0 | 8 | 3504.4 | 4495.4 | 24829.4 | 0.0443 |
| 14 | mm | 14 | 14 | 0 | 5 | 3503.2 | 4494.3 | 24827.1 | 0.0058 |
| 15 | mm | 14 | 14 | 0 | 5 | 3503.1 | 4473.8 | 24806.4 | 0.0350 |
