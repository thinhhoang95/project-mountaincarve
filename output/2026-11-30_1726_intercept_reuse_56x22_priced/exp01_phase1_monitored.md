# Experiment 1: Monitored Phase 1 on KDFW 18R (2026-11-30_1726)

- Waves: 6 (3 nominal, 3 burst requested), max 6 flights per wave; wall 391.9 s.
- Phase 1: explore_iters=10, mm_iters=12, lam_final=12.0; sequencer beam=2, candidates=56, top_k=5, seed=0.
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
| 2 | explore_B | 4 | 4 | 0 | 2 | 1871.0 | 393.3 | 16288.2 | 0.1594 |
| 3 | explore_B | 4 | 4 | 0 | 2 | 1853.6 | 767.5 | 28830.2 | 0.1026 |
| 4 | explore_B | 5 | 5 | 0 | 3 | 1859.9 | 1121.3 | 39590.9 | 0.1097 |
| 5 | explore_B | 5 | 5 | 0 | 2 | 1876.6 | 1451.9 | 48511.3 | 0.1705 |
| 6 | explore_B | 5 | 5 | 0 | 4 | 1871.8 | 1762.7 | 55356.6 | 0.1596 |
| 7 | explore_B | 6 | 6 | 0 | 2 | 1842.1 | 2076.8 | 59623.5 | 0.1422 |
| 8 | explore_B | 6 | 6 | 0 | 3 | 1835.4 | 2326.7 | 60012.7 | 0.1136 |
| 9 | explore_B | 6 | 6 | 0 | 2 | 1836.2 | 2557.1 | 52692.3 | 0.0883 |
| 10 | mm | 6 | 6 | 0 | 3 | 1834.2 | 2320.2 | 52453.4 | 0.0645 |
| 11 | mm | 6 | 6 | 0 | 2 | 1837.1 | 2298.8 | 52434.9 | 0.0276 |
| 12 | mm | 6 | 6 | 0 | 5 | 1824.4 | 2248.7 | 52372.2 | 0.1357 |
| 13 | mm | 6 | 6 | 0 | 4 | 1826.9 | 2237.9 | 52363.9 | 0.0389 |
| 14 | mm | 6 | 6 | 0 | 2 | 1822.7 | 2231.3 | 52353.0 | 0.0165 |
| 15 | mm | 6 | 6 | 0 | 1 | 1822.4 | 2231.2 | 52352.7 | 0.0033 |
| 16 | mm | 6 | 6 | 0 | 2 | 1819.8 | 2229.2 | 52348.1 | 0.0064 |
| 17 | mm | 6 | 6 | 0 | 1 | 1819.1 | 2229.2 | 52347.4 | 0.0018 |
| 18 | mm | 6 | 6 | 0 | 2 | 1818.9 | 2229.2 | 52347.2 | 0.0025 |
| 19 | mm | 6 | 6 | 0 | 2 | 1818.8 | 2227.3 | 52345.1 | 0.0042 |
| 20 | mm | 6 | 6 | 0 | 2 | 1817.8 | 2227.7 | 52344.5 | 0.0024 |
| 21 | mm | 6 | 6 | 0 | 0 | 1817.8 | 2227.7 | 52344.5 | 0.0000 |

## Phase 2 extraction: 6 branches

- `NW_B0` (NW, support=18)
- `NW_B2` (NW, support=2)
- `SW_B0` (SW, support=9)
- `SW_B1` (SW, support=2)
- `NW_B4` (NW, support=1)
- `NW_B5` (NW, support=1)

## Chart-only replay

| Wave | Complete | Off-chart interventions | Failure |
|---|---|---:|---|
| burst_00_KDFW_18R_w023_burst | False | 0 | beam emptied at step 4/6: ace81d-1762977025: placing it leaves a later flight without a legal slot; no compatible assignment among the verified chart levers; missing 6 flights |
| burst_01_KDFW_18R_w038_burst | True | 0 |  |
| burst_02_KDFW_18R_w014_burst | False | 0 | beam emptied at step 5/6: a178de-1762966009: placing it leaves a later flight without a legal slot; no compatible assignment among the verified chart levers; missing 6 flights |
| nominal_00_KDFW_18R_w020_burst | False | 0 | beam emptied at step 5/6: a313bf-1762975026: placing it leaves a later flight without a legal slot; no compatible assignment among the verified chart levers; missing 6 flights |
| nominal_01_KDFW_18R_w016_nominal | True | 0 |  |
| nominal_02_KDFW_18R_w000_nominal | True | 0 |  |

## Extraction diagnostics

Unassigned source flights 1.

- NW: 1 flight(s) unassigned (exceeded 4 branches/stream)
- NW_B0: fit below thresholds after retries (max_dev=0.47 NM, edge_support=0.64, turn_support=0.47)
- SW_B0: fit below thresholds after retries (max_dev=1.02 NM, edge_support=0.65, turn_support=0.32)
- SW_B1: fit below thresholds after retries (max_dev=0.89 NM, edge_support=0.59, turn_support=0.28)
- crossing_altitude: NW_B0: NW_B0 x NW_B2 cross at (-21.9, -28.4) NM with 952 ft separation < 1000 ft (NW_B2 at 12103 ft, NW_B0 at 11151 ft)
- crossing_altitude: NW_B2: NW_B2 x SW_B1 cross at (-14.4, -0.4) NM with 65 ft separation < 1000 ft (SW_B1 at 6626 ft, NW_B2 at 6690 ft)
- crossing_altitude: NW_B2: NW_B2 x NW_B4 cross at (-22.8, -16.6) NM with 142 ft separation < 1000 ft (NW_B4 at 10505 ft, NW_B2 at 10647 ft)
- crossing_altitude: NW_B2: NW_B2 x NW_B5 cross at (-23.3, -10.2) NM with 415 ft separation < 1000 ft (NW_B5 at 10268 ft, NW_B2 at 9852 ft)
- crossing_altitude: SW_B0: SW_B0 x SW_B1 cross at (23.3, -22.0) NM with 694 ft separation < 1000 ft (SW_B1 at 14428 ft, SW_B0 at 13734 ft)
- crossing_altitude: SW_B1: SW_B1 x NW_B5 cross at (-15.8, -1.4) NM with 285 ft separation < 1000 ft (NW_B5 at 6731 ft, SW_B1 at 7016 ft)
