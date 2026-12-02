# Experiment 1: Rung 3: KDFW South Triple Parallels (18R + 17C + 17L, all 4 entries)

- **Runways**: 18R, 17C, 17L (independent parallel final waiver: `0.71` NM; KDFW FAA >= 0.71 NM rule active)
- **Entry points**: NW, SW, NE, SE (all 4 active in every wave)
- **Waves**: 14 train (7N + 7B), 16 disjoint held-out (8N + 8B), 10-10 flights/wave.
- **Config**: explore_iters=10, mm_iters=6, lam_final=12.0, cell_nm=2.0, beam=2, n_candidates=44, top_k=5, seed=0.
- **Phase 1+2 wall time**: 1295.0 s; MM status: `full_bank`, monotone: **True**.
- **Monitor dir**: `monitor/south_triple/`

## 1. Flow Coverage (Train vs Held-Out)

| Stream | Train Flights | Held-Out Flights | Extracted Branches |
| :--- | :---: | :---: | :---: |
| `NE_17C` | 8 | 8 | 3 |
| `NE_17L` | 38 | 41 | 4 |
| `NE_18R` | 0 | 1 | 0 |
| `NW_18R` | 32 | 36 | 3 |
| `SE_17C` | 33 | 35 | 3 |
| `SE_17L` | 2 | 3 | 2 |
| `SE_18R` | 1 | 3 | 1 |
| `SW_17C` | 6 | 3 | 3 |
| `SW_18R` | 20 | 30 | 2 |

## 2. Incomplete / Infeasible Waves & Off-Chart Interventions (Reported Separately)

- **Phase 1 train feasible**: 14/14 (excluded from MM cohort: none; off-chart: 0).
- **In-sample chart-only complete**: Raw 12/14 (incomplete=2, off-chart=0), Deconflicted 12/14 (incomplete=2, off-chart=0).
- **Held-out chart-only complete**:
  - Raw extracted: **12/16** (5/8 N, 7/8 B; incomplete=4, off-chart=0)
  - Deconflicted extracted: **15/16** (7/8 N, 8/8 B; incomplete=1, off-chart=0)
  - Hand-designed baseline: **13/16** (7/8 N, 6/8 B; incomplete=3, off-chart=0)

## 3. Operational Quality on Held-Out Test Set (Completed Waves Only)

| Policy | Complete | Mean Fuel/Wave (kg) | Mean Fuel/Flight (kg) | Mean Delay (s) | P95 Delay (s) | Mean `J_ops` | In-Wave Crossings/Wave |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| Extracted (Raw) | 12/16 | 1379.3 | 137.9 | 116.3 | 339.2 | 3633.8 | 12.8 |
| Extracted (Deconflicted) | 15/16 | 1459.5 | 146.0 | 112.0 | 341.9 | 3488.4 | 8.7 |
| Hand-Designed Baseline | 13/16 | 1658.4 | 165.8 | 164.7 | 430.7 | 4954.1 | 20.6 |

## 4. Extracted Chart Structure & Validation

- **Branches**: 21 (singletons=7, unassigned source flights=13)
- **Crossing altitude violations**: Raw 52 -> Deconflicted **26** (altitude-constrained waypoints added: 29)

| Branch | Entry | Runway | Support | Legs | Edge Sup | Turn Sup | Max Dev (NM) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `NE_17C_B0` | NE | 17C | 4 | 3 | 0.95 | 0.71 | 0.66 |
| `NE_17C_B1` | NE | 17C | 2 | 5 | 0.81 | 0.77 | 0.35 |
| `NE_17C_B2` | NE | 17C | 1 | 5 | 0.88 | 0.79 | 0.68 |
| `NE_17L_B0` | NE | 17L | 26 | 3 | 1.00 | 1.00 | 0.39 |
| `NE_17L_B1` | NE | 17L | 5 | 7 | 0.92 | 0.82 | 0.37 |
| `NE_17L_B2` | NE | 17L | 3 | 5 | 0.88 | 0.80 | 0.74 |
| `NE_17L_B3` | NE | 17L | 1 | 5 | 0.81 | 0.47 | 1.10 |
| `NW_18R_B0` | NW | 18R | 17 | 3 | 0.78 | 0.67 | 0.47 |
| `NW_18R_B1` | NW | 18R | 5 | 4 | 0.96 | 0.92 | 0.21 |
| `NW_18R_B3` | NW | 18R | 1 | 4 | 0.96 | 0.83 | 0.94 |
| `SE_17C_B0` | SE | 17C | 19 | 4 | 0.84 | 0.70 | 1.00 |
| `SE_17C_B1` | SE | 17C | 7 | 4 | 0.90 | 0.75 | 1.43 |
| `SE_17C_B2` | SE | 17C | 4 | 4 | 0.97 | 0.95 | 1.01 |
| `SE_17L_B0` | SE | 17L | 1 | 5 | 0.76 | 0.62 | 1.13 |
| `SE_17L_B1` | SE | 17L | 1 | 5 | 0.91 | 0.82 | 0.20 |
| `SE_18R_B0` | SE | 18R | 1 | 4 | 0.82 | 0.67 | 0.98 |
| `SW_17C_B0` | SW | 17C | 3 | 5 | 0.85 | 0.64 | 0.99 |
| `SW_17C_B1` | SW | 17C | 2 | 5 | 1.00 | 1.00 | 0.97 |
| `SW_17C_B2` | SW | 17C | 1 | 6 | 0.78 | 0.35 | 1.04 |
| `SW_18R_B0` | SW | 18R | 12 | 4 | 0.94 | 0.87 | 1.00 |
| `SW_18R_B1` | SW | 18R | 2 | 6 | 0.85 | 0.52 | 1.03 |

### Held-Out Incomplete Waves (Deconflicted Chart)

- `test_nom_07_KDFW_18R_17C_17L_w095_nominal`: 06a11f-1766003777: chart has no branch for entry fix NE; missing 10 flights

## 5. Phase 1 Convergence History

| Iter | Stage | Eval | Feas | Infeas | Updates | Mean `J_ops` | Penalty Excess | Total Obj | Rel dRho |
| :---: | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| 0 | explore_A | 14 | 14 | 0 | 14 | 3199.9 | 0.0 | 3199.9 | 1.0000 |
| 1 | explore_A | 6 | 6 | 0 | 6 | 2981.3 | 0.0 | 2981.3 | 0.1792 |
| 2 | explore_B | 7 | 7 | 0 | 6 | 2951.5 | 639.2 | 8477.3 | 0.1291 |
| 3 | explore_B | 8 | 8 | 0 | 6 | 2850.1 | 1231.0 | 13213.5 | 0.1064 |
| 4 | explore_B | 9 | 9 | 0 | 7 | 2833.5 | 1781.2 | 17371.1 | 0.0988 |
| 5 | explore_B | 10 | 10 | 0 | 9 | 2774.2 | 2296.8 | 20814.7 | 0.0914 |
| 6 | explore_B | 11 | 11 | 0 | 6 | 2845.6 | 2809.5 | 23677.4 | 0.0840 |
| 7 | explore_B | 12 | 12 | 0 | 10 | 2836.4 | 3323.2 | 25569.5 | 0.0862 |
| 8 | explore_B | 13 | 13 | 0 | 11 | 2862.7 | 3851.6 | 26175.1 | 0.0738 |
| 9 | explore_B | 14 | 14 | 0 | 11 | 2930.3 | 4506.2 | 24266.0 | 0.0635 |
| 10 | mm | 14 | 14 | 0 | 9 | 2922.3 | 4350.5 | 24102.4 | 0.0504 |
| 11 | mm | 14 | 14 | 0 | 7 | 2923.1 | 4342.0 | 24094.7 | 0.0149 |
| 12 | mm | 14 | 14 | 0 | 6 | 2921.4 | 4330.2 | 24081.2 | 0.0196 |
| 13 | mm | 14 | 14 | 0 | 6 | 2917.1 | 4318.7 | 24065.4 | 0.0316 |
| 14 | mm | 14 | 14 | 0 | 7 | 2923.3 | 4304.8 | 24057.7 | 0.0218 |
| 15 | mm | 14 | 14 | 0 | 9 | 2927.9 | 4283.3 | 24040.7 | 0.0410 |
