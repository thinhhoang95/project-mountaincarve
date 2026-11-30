# Experiment 1: Monitored Phase 1 on KDFW 18R (2026-11-29_2348)

- Waves: 6 (3 nominal, 3 burst requested), max 6 flights per wave; wall 127.5 s.
- Phase 1: explore_iters=6, mm_iters=6, lam_final=0.0; sequencer beam=2, candidates=28, top_k=5, seed=0.
- MM status: `full_bank`, monotone: **True**.
- Monitor run dir: `monitor/phase1/` (view with `uv run python -m mountaincarve.monitor`).

## Incomplete / infeasible waves (reported separately)

- Phase 1 off-chart interventions 0.
- Excluded from the MM cohort: none

## Outer loop history (feasible cohort only for fuel / delay terms)

| Iter | Stage | Eval | Feas | Infeas | Updates | Mean J_ops | Penalty excess | Total Obj | Rel dRho |
| :---: | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| 0 | explore_A | 6 | 6 | 0 | 6 | 1944.2 | 0.0 | 1944.2 | 1.0000 |
| 1 | explore_A | 4 | 4 | 0 | 4 | 1884.9 | 0.0 | 1884.9 | 0.2168 |
| 2 | explore_B | 4 | 4 | 0 | 3 | 1846.4 | 0.0 | 1846.4 | 0.2197 |
| 3 | explore_B | 5 | 5 | 0 | 4 | 1845.9 | 0.0 | 1845.9 | 0.1377 |
| 4 | explore_B | 6 | 6 | 0 | 5 | 1777.8 | 0.0 | 1777.8 | 0.1399 |
| 5 | explore_B | 6 | 6 | 0 | 3 | 1752.5 | 0.0 | 1752.5 | 0.1338 |
| 6 | mm | 6 | 6 | 0 | 4 | 1749.4 | 0.0 | 1749.4 | 0.0570 |
| 7 | mm | 6 | 6 | 0 | 3 | 1740.9 | 0.0 | 1740.9 | 0.2070 |
| 8 | mm | 6 | 6 | 0 | 3 | 1720.5 | 0.0 | 1720.5 | 0.1675 |
| 9 | mm | 6 | 6 | 0 | 3 | 1713.2 | 0.0 | 1713.2 | 0.1364 |
| 10 | mm | 6 | 6 | 0 | 5 | 1711.0 | 0.0 | 1711.0 | 0.0478 |
| 11 | mm | 6 | 6 | 0 | 2 | 1706.6 | 0.0 | 1706.6 | 0.1301 |

## Phase 2 extraction: 8 branches

- `NW_B0` (NW, support=15)
- `NW_B1` (NW, support=4)
- `NW_B2` (NW, support=3)
- `NW_B3` (NW, support=1)
- `SW_B0` (SW, support=7)
- `SW_B1` (SW, support=2)
- `SW_B2` (SW, support=1)
- `SW_B3` (SW, support=1)

## Chart-only replay

| Wave | Complete | Off-chart interventions | Failure |
|---|---|---:|---|
| burst_00_KDFW_18R_w023_burst | False | 0 | beam emptied at step 5/6: ab9d9e-1762977093: placing it leaves a later flight without a legal slot; no compatible assignment among the verified chart levers; missing 6 flights |
| burst_01_KDFW_18R_w038_burst | False | 0 | a71337-1762989432: entry is 7.7 NM from the nearest charted IF (entry_capture_nm=6.0); missing 6 flights |
| burst_02_KDFW_18R_w014_burst | False | 0 | beam emptied at step 5/6: a178de-1762966009: placing it leaves a later flight without a legal slot; no compatible assignment among the verified chart levers; missing 6 flights |
| nominal_00_KDFW_18R_w020_burst | True | 0 |  |
| nominal_01_KDFW_18R_w016_nominal | True | 0 |  |
| nominal_02_KDFW_18R_w000_nominal | True | 0 |  |

## Extraction diagnostics

Unassigned source flights 2.

- NW: 2 flight(s) unassigned (exceeded 4 branches/stream)
- NW_B0: fit below thresholds after retries (max_dev=0.47 NM, edge_support=0.60, turn_support=0.47)
- NW_B3: fit below thresholds after retries (max_dev=0.36 NM, edge_support=0.84, turn_support=0.20)
- SW_B2: fit below thresholds after retries (max_dev=1.01 NM, edge_support=0.71, turn_support=0.39)
- SW_B3: fit below thresholds after retries (max_dev=0.85 NM, edge_support=0.60, turn_support=0.42)
- crossing_altitude: NW_B1: NW_B1 x NW_B2 cross at (-13.9, -1.7) NM with 182 ft separation < 1000 ft (NW_B2 at 5986 ft, NW_B1 at 6168 ft)
- crossing_altitude: NW_B1: NW_B1 x SW_B2 cross at (-14.4, -1.8) NM with 434 ft separation < 1000 ft (SW_B2 at 6763 ft, NW_B1 at 6329 ft)
- crossing_altitude: NW_B2: NW_B2 x SW_B2 cross at (-12.1, -8.4) NM with 639 ft separation < 1000 ft (SW_B2 at 8393 ft, NW_B2 at 7753 ft)
- crossing_altitude: SW_B0: SW_B0 x SW_B3 cross at (23.5, -25.4) NM with 245 ft separation < 1000 ft (SW_B3 at 14419 ft, SW_B0 at 14174 ft)
- crossing_altitude: SW_B1: SW_B1 x SW_B3 cross at (23.5, -25.4) NM with 107 ft separation < 1000 ft (SW_B3 at 14430 ft, SW_B1 at 14538 ft)
