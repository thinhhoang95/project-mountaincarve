# Experiment 1: Rung 1: KDFW 18R (1 runway, all 4 entries NW/SW/NE/SE)

- **Runways**: 18R (independent parallel final waiver: `None` NM; single-runway / disabled)
- **Entry points**: NW, SW, NE, SE (all 4 active in every wave)
- **Waves**: 14 train (7N + 7B), 16 disjoint held-out (8N + 8B), 6-6 flights/wave.
- **Config**: explore_iters=10, mm_iters=6, lam_final=12.0, cell_nm=2.0, beam=2, n_candidates=44, top_k=5, seed=0.
- **Phase 1+2 wall time**: 404.6 s; MM status: `full_bank`, monotone: **True**.
- **Monitor dir**: `monitor/18r_4entry/`

## 1. Flow Coverage (Train vs Held-Out)

| Stream | Train Flights | Held-Out Flights | Extracted Branches |
| :--- | :---: | :---: | :---: |
| `NE` | 14 | 17 | 2 |
| `NW` | 27 | 27 | 4 |
| `SE` | 21 | 23 | 2 |
| `SW` | 22 | 29 | 2 |

## 2. Incomplete / Infeasible Waves & Off-Chart Interventions (Reported Separately)

- **Phase 1 train feasible**: 14/14 (excluded from MM cohort: none; off-chart: 0).
- **In-sample chart-only complete**: Raw 11/14 (incomplete=3, off-chart=0), Deconflicted 8/14 (incomplete=6, off-chart=0).
- **Held-out chart-only complete**:
  - Raw extracted: **12/16** (7/8 N, 5/8 B; incomplete=4, off-chart=0)
  - Deconflicted extracted: **8/16** (6/8 N, 2/8 B; incomplete=8, off-chart=0)
  - Hand-designed baseline: **15/16** (7/8 N, 8/8 B; incomplete=1, off-chart=0)

## 3. Operational Quality on Held-Out Test Set (Completed Waves Only)

| Policy | Complete | Mean Fuel/Wave (kg) | Mean Fuel/Flight (kg) | Mean Delay (s) | P95 Delay (s) | Mean `J_ops` | In-Wave Crossings/Wave |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| Extracted (Raw) | 12/16 | 723.6 | 120.6 | 54.7 | 170.5 | 1376.2 | 4.0 |
| Extracted (Deconflicted) | 8/16 | 857.7 | 142.9 | 59.7 | 167.7 | 1545.3 | 3.8 |
| Hand-Designed Baseline | 15/16 | 1018.5 | 169.8 | 136.4 | 309.4 | 2846.5 | 15.0 |

## 4. Extracted Chart Structure & Validation

- **Branches**: 10 (singletons=3, unassigned source flights=1)
- **Crossing altitude violations**: Raw 8 -> Deconflicted **4** (altitude-constrained waypoints added: 15)

| Branch | Entry | Runway | Support | Legs | Edge Sup | Turn Sup | Max Dev (NM) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `NE_B0` | NE | 18R | 12 | 4 | 0.96 | 0.86 | 0.36 |
| `NE_B2` | NE | 18R | 1 | 4 | 0.77 | 0.78 | 0.55 |
| `NW_B0` | NW | 18R | 19 | 4 | 0.80 | 0.60 | 0.58 |
| `NW_B2` | NW | 18R | 2 | 6 | 0.97 | 0.67 | 0.74 |
| `NW_B3` | NW | 18R | 1 | 5 | 0.69 | 0.67 | 1.63 |
| `SE_B0` | SE | 18R | 18 | 5 | 0.81 | 0.71 | 0.99 |
| `SE_B2` | SE | 18R | 1 | 5 | 0.79 | 0.83 | 1.05 |
| `SW_B0` | SW | 18R | 13 | 4 | 0.89 | 0.73 | 1.00 |
| `SW_B1` | SW | 18R | 9 | 5 | 0.97 | 0.89 | 0.82 |
| `NW_B0F` | NW | 18R | 5 | 5 | 0.81 | 0.67 | 2.37 |

### Held-Out Incomplete Waves (Deconflicted Chart)

- `test_burst_00_KDFW_18R_w046_burst`: beam emptied at step 3/6: acb470-1786576856: placing it leaves a later flight without a legal slot; no compatible assignment among the verified chart levers; missing 6 flights
- `test_burst_01_KDFW_18R_w010_burst`: beam emptied at step 4/6: a54c6d-1765984927: placing it leaves a later flight without a legal slot; no compatible assignment among the verified chart levers; missing 6 flights
- `test_burst_02_KDFW_18R_w044_burst`: beam emptied at step 4/6: a24782-1786545920: placing it leaves a later flight without a legal slot; no compatible assignment among the verified chart levers; missing 6 flights
- `test_burst_05_KDFW_18R_w006_nominal`: beam emptied at step 4/6: ac1547-1763583031: placing it leaves a later flight without a legal slot; no compatible assignment among the verified chart levers; missing 6 flights
- `test_burst_06_KDFW_18R_w022_nominal`: beam emptied at step 5/6: a977d4-1778674090: placing it leaves a later flight without a legal slot; no compatible assignment among the verified chart levers; missing 6 flights
- `test_burst_07_KDFW_18R_w032_nominal`: beam emptied at step 3/6: adb0b4-1781703751: no lever fits after 823s (4D sep conflict with a40ca4-1781703863 (dh=0.01NM < 3.0NM, dv=186ft)); no compatible assignment among the verified chart levers; missing 6 flights
- `test_nom_01_KDFW_18R_w011_nominal`: beam emptied at step 4/6: acf5be-1766004026: placing it leaves a later flight without a legal slot; no compatible assignment among the verified chart levers; missing 6 flights
- `test_nom_05_KDFW_18R_w019_nominal`: 71c084-1776257824: entry is 18.9 NM from the nearest charted IF (entry_capture_nm=10.0); missing 6 flights

## 5. Phase 1 Convergence History

| Iter | Stage | Eval | Feas | Infeas | Updates | Mean `J_ops` | Penalty Excess | Total Obj | Rel dRho |
| :---: | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| 0 | explore_A | 14 | 14 | 0 | 14 | 1390.2 | 0.0 | 1390.2 | 1.0000 |
| 1 | explore_A | 6 | 6 | 0 | 5 | 1586.1 | 0.0 | 1586.1 | 0.2047 |
| 2 | explore_B | 7 | 7 | 0 | 6 | 1518.1 | 395.2 | 6799.8 | 0.1284 |
| 3 | explore_B | 8 | 8 | 0 | 7 | 1435.3 | 769.9 | 11337.5 | 0.1206 |
| 4 | explore_B | 9 | 9 | 0 | 6 | 1413.6 | 1126.9 | 15297.0 | 0.0919 |
| 5 | explore_B | 10 | 10 | 0 | 6 | 1379.6 | 1477.6 | 18600.9 | 0.1010 |
| 6 | explore_B | 11 | 11 | 0 | 6 | 1394.4 | 1833.6 | 21250.3 | 0.0967 |
| 7 | explore_B | 12 | 12 | 0 | 4 | 1363.9 | 2197.6 | 22971.5 | 0.0795 |
| 8 | explore_B | 13 | 13 | 0 | 7 | 1367.7 | 2563.9 | 23392.4 | 0.0831 |
| 9 | explore_B | 14 | 14 | 0 | 11 | 1374.9 | 2968.1 | 21172.6 | 0.0944 |
| 10 | mm | 14 | 14 | 0 | 9 | 1378.7 | 2704.1 | 20912.3 | 0.0794 |
| 11 | mm | 14 | 14 | 0 | 6 | 1375.2 | 2698.1 | 20902.8 | 0.0143 |
| 12 | mm | 14 | 14 | 0 | 6 | 1384.9 | 2658.7 | 20873.2 | 0.0558 |
| 13 | mm | 14 | 14 | 0 | 6 | 1382.1 | 2646.2 | 20857.8 | 0.0284 |
| 14 | mm | 14 | 14 | 0 | 4 | 1384.3 | 2631.7 | 20845.5 | 0.0223 |
| 15 | mm | 14 | 14 | 0 | 5 | 1385.4 | 2624.7 | 20839.7 | 0.0178 |
