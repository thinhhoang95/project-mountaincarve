# Experiment 1: Rung 1: KDFW 18R (1 runway, all 4 entries NW/SW/NE/SE)

- **Runways**: 18R (independent parallel final waiver: `None` NM; single-runway / disabled)
- **Entry points**: NW, SW, NE, SE (all 4 active in every wave)
- **Waves**: 14 train (7N + 7B), 16 disjoint held-out (8N + 8B), 6-6 flights/wave.
- **Config**: explore_iters=10, mm_iters=6, lam_final=12.0, cell_nm=2.0, beam=2, n_candidates=44, top_k=5, seed=0.
- **Phase 1+2 wall time**: 286.0 s; MM status: `full_bank`, monotone: **True**.
- **Monitor dir**: `monitor/18r_4entry/`

## 1. Flow Coverage (Train vs Held-Out)

| Stream | Train Flights | Held-Out Flights | Extracted Branches |
| :--- | :---: | :---: | :---: |
| `NE` | 14 | 17 | 3 |
| `NW` | 27 | 27 | 4 |
| `SE` | 21 | 23 | 3 |
| `SW` | 22 | 29 | 2 |

## 2. Incomplete / Infeasible Waves & Off-Chart Interventions (Reported Separately)

- **Phase 1 train feasible**: 14/14 (excluded from MM cohort: none; off-chart: 0).
- **In-sample chart-only complete**: Raw 12/14 (incomplete=2, off-chart=0), Deconflicted 12/14 (incomplete=2, off-chart=0).
- **Held-out chart-only complete**:
  - Raw extracted: **13/16** (7/8 N, 6/8 B; incomplete=3, off-chart=0)
  - Deconflicted extracted: **13/16** (7/8 N, 6/8 B; incomplete=3, off-chart=0)
  - Hand-designed baseline: **15/16** (7/8 N, 8/8 B; incomplete=1, off-chart=0)

## 3. Operational Quality on Held-Out Test Set (Completed Waves Only)

| Policy | Complete | Mean Fuel/Wave (kg) | Mean Fuel/Flight (kg) | Mean Delay (s) | P95 Delay (s) | Mean `J_ops` | In-Wave Crossings/Wave |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| Extracted (Raw) | 13/16 | 741.4 | 123.6 | 46.4 | 171.1 | 1420.3 | 6.5 |
| Extracted (Deconflicted) | 13/16 | 758.5 | 126.4 | 48.4 | 171.1 | 1440.7 | 6.2 |
| Hand-Designed Baseline | 15/16 | 1018.5 | 169.7 | 136.5 | 309.4 | 2846.6 | 15.0 |

## 4. Extracted Chart Structure & Validation

- **Branches**: 12 (singletons=4, unassigned source flights=4)
- **Crossing altitude violations**: Raw 11 -> Deconflicted **8** (altitude-constrained waypoints added: 7)

| Branch | Entry | Runway | Support | Legs | Edge Sup | Turn Sup | Max Dev (NM) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `NE_B0` | NE | 18R | 10 | 3 | 0.92 | 0.79 | 0.36 |
| `NE_B2` | NE | 18R | 1 | 5 | 0.75 | 0.60 | 1.78 |
| `NE_B3` | NE | 18R | 1 | 3 | 0.39 | 0.23 | 1.38 |
| `NW_B0` | NW | 18R | 19 | 4 | 0.88 | 0.84 | 0.45 |
| `NW_B1` | NW | 18R | 2 | 5 | 0.59 | 0.57 | 2.91 |
| `NW_B2` | NW | 18R | 2 | 3 | 1.00 | 1.00 | 0.22 |
| `SE_B0` | SE | 18R | 17 | 5 | 0.88 | 0.86 | 0.99 |
| `SE_B2` | SE | 18R | 1 | 5 | 0.91 | 0.68 | 0.85 |
| `SE_B3` | SE | 18R | 1 | 5 | 0.82 | 0.75 | 1.05 |
| `SW_B0` | SW | 18R | 15 | 4 | 0.89 | 0.73 | 1.00 |
| `SW_B1` | SW | 18R | 7 | 5 | 0.97 | 0.89 | 0.82 |
| `NW_B0F` | NW | 18R | 2 | 4 | 0.92 | 0.84 | 4.05 |

### Held-Out Incomplete Waves (Deconflicted Chart)

- `test_burst_00_KDFW_18R_w046_burst`: beam emptied at step 5/6: a708b0-1786577163: placing it leaves a later flight without a legal slot; no compatible assignment among the verified chart levers; missing 6 flights
- `test_burst_05_KDFW_18R_w006_nominal`: beam emptied at step 4/6: ac1547-1763583031: placing it leaves a later flight without a legal slot; no compatible assignment among the verified chart levers; missing 6 flights
- `test_nom_05_KDFW_18R_w019_nominal`: 71c084-1776257824: entry is 17.5 NM from the nearest charted IF (entry_capture_nm=10.0); missing 6 flights

## 5. Phase 1 Convergence History

| Iter | Stage | Eval | Feas | Infeas | Updates | Mean `J_ops` | Penalty Excess | Total Obj | Rel dRho |
| :---: | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| 0 | explore_A | 14 | 14 | 0 | 14 | 1390.2 | 0.0 | 1390.2 | 1.0000 |
| 1 | explore_A | 6 | 6 | 0 | 5 | 1586.1 | 0.0 | 1586.1 | 0.2047 |
| 2 | explore_B | 7 | 7 | 0 | 6 | 1518.0 | 395.2 | 6799.8 | 0.1284 |
| 3 | explore_B | 8 | 8 | 0 | 6 | 1435.8 | 769.9 | 11338.1 | 0.1201 |
| 4 | explore_B | 9 | 9 | 0 | 6 | 1414.2 | 1127.0 | 15297.6 | 0.0919 |
| 5 | explore_B | 10 | 10 | 0 | 5 | 1379.5 | 1477.7 | 18600.9 | 0.0995 |
| 6 | explore_B | 11 | 11 | 0 | 5 | 1395.3 | 1833.7 | 21251.3 | 0.0967 |
| 7 | explore_B | 12 | 12 | 0 | 3 | 1361.3 | 2200.3 | 22971.6 | 0.0724 |
| 8 | explore_B | 13 | 13 | 0 | 9 | 1366.3 | 2566.9 | 23394.0 | 0.0761 |
| 9 | explore_B | 14 | 14 | 0 | 11 | 1361.7 | 2963.0 | 21154.2 | 0.0857 |
| 10 | mm | 14 | 14 | 0 | 9 | 1379.7 | 2698.9 | 20908.1 | 0.0826 |
| 11 | mm | 14 | 14 | 0 | 7 | 1375.7 | 2683.7 | 20889.0 | 0.0229 |
| 12 | mm | 14 | 14 | 0 | 2 | 1375.6 | 2682.9 | 20888.0 | 0.0019 |
| 13 | mm | 14 | 14 | 0 | 5 | 1370.8 | 2663.1 | 20863.4 | 0.0266 |
| 14 | mm | 14 | 14 | 0 | 6 | 1370.0 | 2657.3 | 20856.8 | 0.0096 |
| 15 | mm | 14 | 14 | 0 | 5 | 1369.8 | 2655.2 | 20854.6 | 0.0073 |
