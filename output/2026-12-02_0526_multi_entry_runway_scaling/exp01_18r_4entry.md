# Experiment 1: Rung 1: KDFW 18R (1 runway, all 4 entries NW/SW/NE/SE)

- **Runways**: 18R (independent parallel final waiver: `None` NM; single-runway / disabled)
- **Entry points**: NW, SW, NE, SE (all 4 active in every wave)
- **Waves**: 10 train (5N + 5B), 12 disjoint held-out (8N + 8B), 6-6 flights/wave.
- **Config**: explore_iters=10, mm_iters=6, lam_final=12.0, cell_nm=2.0, beam=2, n_candidates=44, top_k=5, seed=0.
- **Phase 1+2 wall time**: 260.2 s; MM status: `subset`, monotone: **True**.
- **Monitor dir**: `monitor/18r_4entry/`

## 1. Flow Coverage (Train vs Held-Out)

| Stream | Train Flights | Held-Out Flights | Extracted Branches |
| :--- | :---: | :---: | :---: |
| `NE` | 11 | 12 | 2 |
| `NW` | 19 | 19 | 4 |
| `SE` | 14 | 17 | 2 |
| `SW` | 16 | 24 | 3 |

## 2. Incomplete / Infeasible Waves & Off-Chart Interventions (Reported Separately)

- **Phase 1 train feasible**: 9/10 (excluded from MM cohort: train_burst_04_KDFW_18R_w024_burst; off-chart: 0).
- **In-sample chart-only complete**: Raw 6/10 (incomplete=4, off-chart=0), Deconflicted 6/10 (incomplete=4, off-chart=0).
- **Held-out chart-only complete**:
  - Raw extracted: **3/12** (2/6 N, 1/6 B; incomplete=9, off-chart=0)
  - Deconflicted extracted: **3/12** (2/6 N, 1/6 B; incomplete=9, off-chart=0)
  - Hand-designed baseline: **3/12** (1/6 N, 2/6 B; incomplete=9, off-chart=0)

## 3. Operational Quality on Held-Out Test Set (Completed Waves Only)

| Policy | Complete | Mean Fuel/Wave (kg) | Mean Fuel/Flight (kg) | Mean Delay (s) | P95 Delay (s) | Mean `J_ops` | In-Wave Crossings/Wave |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| Extracted (Raw) | 3/12 | 722.7 | 120.5 | 38.9 | 135.6 | 1352.5 | 7.0 |
| Extracted (Deconflicted) | 3/12 | 740.7 | 123.5 | 43.1 | 152.7 | 1368.8 | 6.0 |
| Hand-Designed Baseline | 3/12 | 1198.6 | 199.8 | 168.2 | 350.7 | 3312.4 | 15.0 |

## 4. Extracted Chart Structure & Validation

- **Branches**: 11 (singletons=3, unassigned source flights=1)
- **Crossing altitude violations**: Raw 6 -> Deconflicted **0** (altitude-constrained waypoints added: 3)

| Branch | Entry | Runway | Support | Legs | Edge Sup | Turn Sup | Max Dev (NM) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `NE_B0` | NE | 18R | 7 | 3 | 0.96 | 0.93 | 0.38 |
| `NE_B1` | NE | 18R | 3 | 3 | 0.78 | 0.69 | 1.44 |
| `NW_B0` | NW | 18R | 8 | 5 | 0.81 | 0.79 | 0.46 |
| `NW_B1` | NW | 18R | 4 | 4 | 0.96 | 0.92 | 0.25 |
| `NW_B3` | NW | 18R | 1 | 4 | 0.71 | 0.42 | 2.83 |
| `SE_B0` | SE | 18R | 12 | 7 | 0.71 | 0.52 | 0.99 |
| `SW_B0` | SW | 18R | 13 | 5 | 0.78 | 0.50 | 1.01 |
| `SW_B1` | SW | 18R | 1 | 7 | 0.86 | 0.60 | 1.03 |
| `NW_B0F` | NW | 18R | 1 | 5 | 0.64 | 0.52 | 2.49 |
| `SE_B0F` | SE | 18R | 9 | 7 | 0.74 | 0.53 | 2.13 |
| `SW_B0F` | SW | 18R | 3 | 5 | 0.76 | 0.45 | 1.77 |

### Held-Out Incomplete Waves (Deconflicted Chart)

- `test_burst_00_KDFW_18R_w046_burst`: a83f56-1786577094: no valid on-chart lever (20 simulated, 0 reached the gate); missing 6 flights
- `test_burst_01_KDFW_18R_w010_burst`: beam emptied at step 5/6: a3add3-1765985041: placing it leaves a later flight without a legal slot; no compatible assignment among the verified chart levers; missing 6 flights
- `test_burst_02_KDFW_18R_w044_burst`: a24782-1786545920: no valid on-chart lever (20 simulated, 0 reached the gate); missing 6 flights
- `test_burst_04_KDFW_18R_w016_burst`: a32f1b-1773842040: no valid on-chart lever (20 simulated, 0 reached the gate); missing 6 flights
- `test_burst_05_KDFW_18R_w006_nominal`: a26025-1763583121: no valid on-chart lever (25 simulated, 0 reached the gate); missing 6 flights
- `test_nom_00_KDFW_18R_w026_nominal`: a8e6f2-1778703229: entry is 10.4 NM from the nearest charted IF (entry_capture_nm=6.0); missing 6 flights
- `test_nom_02_KDFW_18R_w039_nominal`: beam emptied at step 2/6: a301d8-1784170889: placing it leaves a later flight without a legal slot; no compatible assignment among the verified chart levers; missing 6 flights
- `test_nom_04_KDFW_18R_w036_nominal`: a0d72b-1781747077: no valid on-chart lever (20 simulated, 0 reached the gate); missing 6 flights
- `test_nom_05_KDFW_18R_w034_nominal`: ab4af1-1781728687: no valid on-chart lever (20 simulated, 0 reached the gate); missing 6 flights

## 5. Phase 1 Convergence History

| Iter | Stage | Eval | Feas | Infeas | Updates | Mean `J_ops` | Penalty Excess | Total Obj | Rel dRho |
| :---: | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| 0 | explore_A | 10 | 9 | 1 | 9 | 1426.7 | 0.0 | 1426.7 | 1.0000 |
| 1 | explore_A | 6 | 6 | 0 | 6 | 1449.6 | 0.0 | 1449.6 | 0.1758 |
| 2 | explore_B | 6 | 6 | 0 | 4 | 1435.2 | 392.5 | 6714.3 | 0.1198 |
| 3 | explore_B | 7 | 7 | 0 | 7 | 1372.1 | 763.7 | 11268.2 | 0.1260 |
| 4 | explore_B | 8 | 8 | 0 | 4 | 1333.2 | 1118.0 | 15207.7 | 0.1069 |
| 5 | explore_B | 8 | 8 | 0 | 4 | 1329.9 | 1459.3 | 18532.9 | 0.1108 |
| 6 | explore_B | 8 | 8 | 0 | 4 | 1321.7 | 1798.0 | 21142.0 | 0.0933 |
| 7 | explore_B | 9 | 8 | 1 | 0 | 1321.7 | 2145.2 | 22876.9 | 0.0563 |
| 8 | explore_B | 10 | 9 | 1 | 4 | 1361.0 | 2490.9 | 23312.7 | 0.0686 |
| 9 | explore_B | 10 | 9 | 1 | 3 | 1360.9 | 2870.4 | 21060.9 | 0.0432 |
| 10 | mm | 9 | 9 | 0 | 6 | 1378.3 | 2727.3 | 20935.2 | 0.1811 |
| 11 | mm | 9 | 9 | 0 | 5 | 1388.1 | 2696.1 | 20913.7 | 0.0515 |
| 12 | mm | 9 | 9 | 0 | 4 | 1394.6 | 2663.1 | 20887.3 | 0.0453 |
| 13 | mm | 9 | 9 | 0 | 4 | 1391.8 | 2644.7 | 20866.1 | 0.0357 |
| 14 | mm | 9 | 9 | 0 | 6 | 1388.9 | 2623.3 | 20841.7 | 0.0466 |
| 15 | mm | 9 | 9 | 0 | 6 | 1399.7 | 2541.1 | 20770.4 | 0.1284 |
