# Experiment 1: Monitored Phase 1 on KDFW 18R (2026-11-30_0851)

- Waves: 6 (3 nominal, 3 burst requested), max 6 flights per wave; wall 185.1 s.
- Phase 1: explore_iters=6, mm_iters=6, lam_final=12.0; sequencer beam=2, candidates=28, top_k=5, seed=0.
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
| 2 | explore_B | 4 | 4 | 0 | 2 | 1850.6 | 769.5 | 28829.1 | 0.1498 |
| 3 | explore_B | 5 | 5 | 0 | 2 | 1849.1 | 1474.5 | 48506.3 | 0.1091 |
| 4 | explore_B | 6 | 6 | 0 | 3 | 1794.8 | 2162.8 | 59662.2 | 0.1041 |
| 5 | explore_B | 6 | 6 | 0 | 5 | 1804.2 | 2842.0 | 52945.3 | 0.0580 |
| 6 | mm | 6 | 6 | 0 | 3 | 1794.7 | 2743.8 | 52837.6 | 0.0361 |
| 7 | mm | 6 | 6 | 0 | 2 | 1792.3 | 2734.0 | 52825.4 | 0.0352 |
| 8 | mm | 6 | 6 | 0 | 3 | 1791.6 | 2720.9 | 52811.5 | 0.0227 |
| 9 | mm | 6 | 6 | 0 | 1 | 1798.8 | 2691.0 | 52788.9 | 0.0349 |
| 10 | mm | 6 | 6 | 0 | 0 | 1798.8 | 2691.0 | 52788.9 | 0.0000 |

## Phase 2 extraction: 8 branches

- `NW_B0` (NW, support=15)
- `NW_B3` (NW, support=1)
- `SW_B0` (SW, support=6)
- `SW_B1` (SW, support=1)
- `NW_B4` (NW, support=1)
- `NW_B5` (NW, support=1)
- `SW_B4` (SW, support=1)
- `SW_B5` (SW, support=1)

## Chart-only replay

| Wave | Complete | Off-chart interventions | Failure |
|---|---|---:|---|
| burst_00_KDFW_18R_w023_burst | True | 0 |  |
| burst_01_KDFW_18R_w038_burst | True | 0 |  |
| burst_02_KDFW_18R_w014_burst | True | 0 |  |
| nominal_00_KDFW_18R_w020_burst | True | 0 |  |
| nominal_01_KDFW_18R_w016_nominal | True | 0 |  |
| nominal_02_KDFW_18R_w000_nominal | True | 0 |  |

## Extraction diagnostics

Unassigned source flights 0.

- NW_B3: fit below thresholds after retries (max_dev=0.38 NM, edge_support=0.78, turn_support=0.25)
- SW_B1: fit below thresholds after retries (max_dev=1.02 NM, edge_support=0.57, turn_support=0.32)
- crossing_altitude: SW_B0: SW_B0 x SW_B5 cross at (15.0, -20.4) NM with 355 ft separation < 1000 ft (SW_B5 at 12208 ft, SW_B0 at 11853 ft)
- crossing_altitude: SW_B1: SW_B1 x NW_B4 cross at (-20.7, -6.8) NM with 970 ft separation < 1000 ft (NW_B4 at 8513 ft, SW_B1 at 9484 ft)
- crossing_altitude: NW_B4: NW_B4 x NW_B5 cross at (-16.6, -4.5) NM with 186 ft separation < 1000 ft (NW_B5 at 7341 ft, NW_B4 at 7155 ft)
