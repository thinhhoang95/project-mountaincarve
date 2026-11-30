# Experiment 1: Monitored Phase 1 on KDFW 18R (2026-11-30_1714)

- Waves: 6 (3 nominal, 3 burst requested), max 6 flights per wave; wall 336.2 s.
- Phase 1: explore_iters=10, mm_iters=12, lam_final=0.0; sequencer beam=2, candidates=56, top_k=5, seed=0.
- MM status: `full_bank`, monotone: **True**.
- Monitor run dir: `monitor/phase1/` (view with `uv run python -m mountaincarve.monitor`).

## Incomplete / infeasible waves (reported separately)

- Phase 1 off-chart interventions 0.
- Excluded from the MM cohort: none

## Outer loop history (feasible cohort only for fuel / delay terms)

| Iter | Stage | Eval | Feas | Infeas | Updates | Mean J_ops | Penalty excess | Total Obj | Rel dRho |
| :---: | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| 0 | explore_A | 6 | 6 | 0 | 6 | 1907.7 | 0.0 | 1907.7 | 1.0000 |
| 1 | explore_A | 4 | 4 | 0 | 3 | 1903.7 | 0.0 | 1903.7 | 0.1654 |
| 2 | explore_B | 4 | 4 | 0 | 3 | 1892.3 | 0.0 | 1892.3 | 0.1268 |
| 3 | explore_B | 4 | 4 | 0 | 2 | 1884.5 | 0.0 | 1884.5 | 0.1255 |
| 4 | explore_B | 5 | 5 | 0 | 4 | 1889.7 | 0.0 | 1889.7 | 0.1080 |
| 5 | explore_B | 5 | 5 | 0 | 4 | 1868.8 | 0.0 | 1868.8 | 0.1394 |
| 6 | explore_B | 5 | 5 | 0 | 3 | 1849.5 | 0.0 | 1849.5 | 0.2002 |
| 7 | explore_B | 6 | 6 | 0 | 4 | 1759.7 | 0.0 | 1759.7 | 0.1769 |
| 8 | explore_B | 6 | 6 | 0 | 4 | 1746.7 | 0.0 | 1746.7 | 0.1320 |
| 9 | explore_B | 6 | 6 | 0 | 5 | 1732.5 | 0.0 | 1732.5 | 0.1013 |
| 10 | mm | 6 | 6 | 0 | 6 | 1708.6 | 0.0 | 1708.6 | 0.1546 |
| 11 | mm | 6 | 6 | 0 | 4 | 1707.1 | 0.0 | 1707.1 | 0.0837 |
| 12 | mm | 6 | 6 | 0 | 2 | 1705.9 | 0.0 | 1705.9 | 0.1177 |
| 13 | mm | 6 | 6 | 0 | 4 | 1704.2 | 0.0 | 1704.2 | 0.0258 |
| 14 | mm | 6 | 6 | 0 | 3 | 1695.2 | 0.0 | 1695.2 | 0.1261 |
| 15 | mm | 6 | 6 | 0 | 4 | 1693.5 | 0.0 | 1693.5 | 0.0549 |
| 16 | mm | 6 | 6 | 0 | 1 | 1692.9 | 0.0 | 1692.9 | 0.0695 |
| 17 | mm | 6 | 6 | 0 | 3 | 1688.1 | 0.0 | 1688.1 | 0.1005 |
| 18 | mm | 6 | 6 | 0 | 2 | 1683.9 | 0.0 | 1683.9 | 0.0541 |
| 19 | mm | 6 | 6 | 0 | 2 | 1679.4 | 0.0 | 1679.4 | 0.0749 |
| 20 | mm | 6 | 6 | 0 | 4 | 1677.4 | 0.0 | 1677.4 | 0.0659 |
| 21 | mm | 6 | 6 | 0 | 3 | 1671.0 | 0.0 | 1671.0 | 0.0412 |

## Phase 2 extraction: 7 branches

- `NW_B0` (NW, support=15)
- `NW_B1` (NW, support=4)
- `NW_B2` (NW, support=3)
- `NW_B3` (NW, support=1)
- `SW_B0` (SW, support=6)
- `SW_B1` (SW, support=3)
- `SW_B2` (SW, support=1)

## Chart-only replay

| Wave | Complete | Off-chart interventions | Failure |
|---|---|---:|---|
| burst_00_KDFW_18R_w023_burst | False | 0 | beam emptied at step 5/6: ab9d9e-1762977093: placing it leaves a later flight without a legal slot; no compatible assignment among the verified chart levers; missing 6 flights |
| burst_01_KDFW_18R_w038_burst | False | 0 | a71337-1762989432: entry is 7.7 NM from the nearest charted IF (entry_capture_nm=6.0); missing 6 flights |
| burst_02_KDFW_18R_w014_burst | False | 0 | beam emptied at step 5/6: a178de-1762966009: no lever fits after 910s (4D sep conflict with a21839-1762966111 (dh=1.98NM < 3.0NM, dv=1000ft)); no compatible assignment among the verified chart levers; missing 6 flights |
| nominal_00_KDFW_18R_w020_burst | True | 0 |  |
| nominal_01_KDFW_18R_w016_nominal | True | 0 |  |
| nominal_02_KDFW_18R_w000_nominal | True | 0 |  |

## Extraction diagnostics

Unassigned source flights 2.

- NW: 2 flight(s) unassigned (exceeded 4 branches/stream)
- NW_B0: fit below thresholds after retries (max_dev=0.47 NM, edge_support=0.64, turn_support=0.47)
- NW_B3: fit below thresholds after retries (max_dev=3.82 NM, edge_support=0.56, turn_support=0.44)
- SW_B0: fit below thresholds after retries (max_dev=1.48 NM, edge_support=0.59, turn_support=0.48)
- SW_B2: fit below thresholds after retries (max_dev=1.05 NM, edge_support=0.54, turn_support=0.45)
- crossing_altitude: NW_B1: NW_B1 x NW_B2 cross at (-11.7, -1.0) NM with 248 ft separation < 1000 ft (NW_B2 at 5886 ft, NW_B1 at 6133 ft)
- crossing_altitude: NW_B1: NW_B1 x SW_B1 cross at (-11.2, -0.9) NM with 686 ft separation < 1000 ft (SW_B1 at 5285 ft, NW_B1 at 5971 ft)
- crossing_altitude: NW_B1: NW_B1 x SW_B2 cross at (-16.6, -6.1) NM with 16 ft separation < 1000 ft (SW_B2 at 8153 ft, NW_B1 at 8137 ft)
- crossing_altitude: NW_B2: NW_B2 x NW_B3 cross at (-11.1, -0.6) NM with 318 ft separation < 1000 ft (NW_B3 at 5402 ft, NW_B2 at 5720 ft)
- crossing_altitude: NW_B3: NW_B3 x SW_B1 cross at (-10.5, -0.5) NM with 128 ft separation < 1000 ft (SW_B1 at 5105 ft, NW_B3 at 5233 ft)
- crossing_altitude: NW_B3: NW_B3 x SW_B2 cross at (-15.4, -1.0) NM with 233 ft separation < 1000 ft (SW_B2 at 6922 ft, NW_B3 at 6689 ft)
