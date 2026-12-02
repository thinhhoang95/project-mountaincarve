# Experiment 2: Rung 2: KDFW South Dual Parallels (18R + 17C, all 4 entries)

- **Runways**: 18R, 17C (independent parallel final waiver: `0.71` NM; KDFW FAA >= 0.71 NM rule active)
- **Entry points**: NW, SW, NE, SE (all 4 active in every wave)
- **Waves**: 14 train (7N + 7B), 16 disjoint held-out (8N + 8B), 8-8 flights/wave.
- **Config**: explore_iters=10, mm_iters=6, lam_final=12.0, cell_nm=2.0, beam=2, n_candidates=44, top_k=5, seed=0.
- **Phase 1+2 wall time**: 541.7 s; MM status: `full_bank`, monotone: **True**.
- **Monitor dir**: `monitor/south_dual/`

## 1. Flow Coverage (Train vs Held-Out)

| Stream | Train Flights | Held-Out Flights | Extracted Branches |
| :--- | :---: | :---: | :---: |
| `NE_17C` | 29 | 25 | 3 |
| `NE_18R` | 1 | 4 | 1 |
| `NW_17C` | 2 | 0 | 1 |
| `NW_18R` | 33 | 30 | 3 |
| `SE_17C` | 21 | 40 | 3 |
| `SE_18R` | 4 | 2 | 2 |
| `SW_17C` | 5 | 2 | 3 |
| `SW_18R` | 17 | 25 | 2 |

## 2. Incomplete / Infeasible Waves & Off-Chart Interventions (Reported Separately)

- **Phase 1 train feasible**: 14/14 (excluded from MM cohort: none; off-chart: 0).
- **In-sample chart-only complete**: Raw 14/14 (incomplete=0, off-chart=0), Deconflicted 14/14 (incomplete=0, off-chart=0).
- **Held-out chart-only complete**:
  - Raw extracted: **15/16** (7/8 N, 8/8 B; incomplete=1, off-chart=0)
  - Deconflicted extracted: **15/16** (7/8 N, 8/8 B; incomplete=1, off-chart=0)
  - Hand-designed baseline: **15/16** (7/8 N, 8/8 B; incomplete=1, off-chart=0)

## 3. Operational Quality on Held-Out Test Set (Completed Waves Only)

| Policy | Complete | Mean Fuel/Wave (kg) | Mean Fuel/Flight (kg) | Mean Delay (s) | P95 Delay (s) | Mean `J_ops` | In-Wave Crossings/Wave |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| Extracted (Raw) | 15/16 | 992.8 | 124.1 | 66.4 | 236.2 | 2179.1 | 9.7 |
| Extracted (Deconflicted) | 15/16 | 1103.8 | 138.0 | 72.1 | 268.5 | 2315.5 | 8.7 |
| Hand-Designed Baseline | 15/16 | 1344.8 | 168.1 | 150.4 | 352.5 | 3709.8 | 14.0 |

## 4. Extracted Chart Structure & Validation

- **Branches**: 18 (singletons=6, unassigned source flights=8)
- **Crossing altitude violations**: Raw 50 -> Deconflicted **29** (altitude-constrained waypoints added: 26)

| Branch | Entry | Runway | Support | Legs | Edge Sup | Turn Sup | Max Dev (NM) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `NE_17C_B0` | NE | 17C | 19 | 3 | 0.96 | 0.93 | 0.11 |
| `NE_17C_B2` | NE | 17C | 2 | 3 | 0.73 | 0.64 | 0.35 |
| `NE_17C_B3` | NE | 17C | 1 | 6 | 0.71 | 0.31 | 1.76 |
| `NE_18R_B0` | NE | 18R | 1 | 7 | 0.93 | 0.76 | 0.55 |
| `NW_17C_B0` | NW | 17C | 2 | 3 | 0.88 | 0.69 | 0.41 |
| `NW_18R_B0` | NW | 18R | 21 | 3 | 0.81 | 0.68 | 0.44 |
| `NW_18R_B1` | NW | 18R | 4 | 5 | 0.89 | 0.71 | 0.58 |
| `NW_18R_B3` | NW | 18R | 2 | 5 | 0.97 | 0.89 | 1.05 |
| `SE_17C_B0` | SE | 17C | 16 | 4 | 0.84 | 0.75 | 1.00 |
| `SE_17C_B1` | SE | 17C | 4 | 7 | 0.80 | 0.60 | 1.35 |
| `SE_17C_B2` | SE | 17C | 1 | 5 | 0.86 | 0.64 | 1.04 |
| `SE_18R_B0` | SE | 18R | 3 | 5 | 0.82 | 0.67 | 0.93 |
| `SE_18R_B1` | SE | 18R | 1 | 6 | 0.84 | 0.69 | 0.93 |
| `SW_17C_B0` | SW | 17C | 3 | 4 | 0.88 | 0.67 | 0.97 |
| `SW_17C_B1` | SW | 17C | 1 | 5 | 0.71 | 0.28 | 1.02 |
| `SW_17C_B2` | SW | 17C | 1 | 5 | 0.82 | 0.33 | 0.71 |
| `SW_18R_B0` | SW | 18R | 15 | 4 | 0.82 | 0.68 | 1.00 |
| `SW_18R_B1` | SW | 18R | 2 | 6 | 0.89 | 0.77 | 1.06 |

### Held-Out Incomplete Waves (Deconflicted Chart)

- `test_nom_01_KDFW_18R_17C_w109_nominal`: beam emptied at step 5/8: ac72af-1765979652: placing it leaves a later flight without a legal slot; no compatible assignment among the verified chart levers; missing 8 flights

## 5. Phase 1 Convergence History

| Iter | Stage | Eval | Feas | Infeas | Updates | Mean `J_ops` | Penalty Excess | Total Obj | Rel dRho |
| :---: | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| 0 | explore_A | 14 | 14 | 0 | 14 | 2080.9 | 0.0 | 2080.9 | 1.0000 |
| 1 | explore_A | 6 | 6 | 0 | 5 | 2084.9 | 0.0 | 2084.9 | 0.1994 |
| 2 | explore_B | 7 | 7 | 0 | 7 | 2086.3 | 501.2 | 7474.0 | 0.1485 |
| 3 | explore_B | 8 | 8 | 0 | 6 | 2043.1 | 975.4 | 12150.9 | 0.1024 |
| 4 | explore_B | 9 | 9 | 0 | 6 | 2042.7 | 1424.9 | 16224.1 | 0.1001 |
| 5 | explore_B | 10 | 10 | 0 | 5 | 2026.8 | 1858.9 | 19629.4 | 0.0854 |
| 6 | explore_B | 11 | 11 | 0 | 5 | 2009.8 | 2287.3 | 22319.4 | 0.0780 |
| 7 | explore_B | 12 | 12 | 0 | 7 | 1963.3 | 2703.5 | 24076.8 | 0.0651 |
| 8 | explore_B | 13 | 13 | 0 | 6 | 2009.1 | 3131.7 | 24601.6 | 0.0724 |
| 9 | explore_B | 14 | 14 | 0 | 10 | 2024.1 | 3635.4 | 22489.0 | 0.0644 |
| 10 | mm | 14 | 14 | 0 | 9 | 2053.8 | 3450.2 | 22333.6 | 0.1036 |
| 11 | mm | 14 | 14 | 0 | 7 | 2057.4 | 3407.0 | 22294.0 | 0.0525 |
| 12 | mm | 14 | 14 | 0 | 3 | 2055.2 | 3402.5 | 22287.2 | 0.0090 |
| 13 | mm | 14 | 14 | 0 | 3 | 2070.5 | 3340.6 | 22240.6 | 0.0631 |
| 14 | mm | 14 | 14 | 0 | 6 | 2065.2 | 3326.4 | 22221.2 | 0.0249 |
| 15 | mm | 14 | 14 | 0 | 3 | 2064.4 | 3321.5 | 22215.4 | 0.0114 |
