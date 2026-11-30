# Experiment 1: Monitored Phase 1 on KDFW 18R (2026-11-29_1850)

- Waves: 6 (3 nominal, 3 burst requested), max 6 flights per wave; wall 129.0 s.
- Phase 1: explore_iters=6, mm_iters=6, lam_final=12.0; sequencer beam=2, candidates=28, top_k=5, seed=0.
- MM status: `full_bank`, monotone: **True**.
- Monitor run dir: `monitor/phase1/` (view with `uv run python -m mountaincarve.monitor`).

## Incomplete / infeasible waves (reported separately)

- Excluded from the MM cohort: none

## Outer loop history (feasible cohort only for fuel / delay terms)

| Iter | Stage | Eval | Feas | Infeas | Updates | Mean J_ops | Penalty excess | Total Obj | Rel dRho |
| :---: | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| 0 | explore_A | 6 | 6 | 0 | 6 | 1944.2 | 0.0 | 1944.2 | 1.0000 |
| 1 | explore_A | 4 | 4 | 0 | 4 | 1884.9 | 0.0 | 1884.9 | 0.2168 |
| 2 | explore_B | 4 | 4 | 0 | 2 | 1854.9 | 770.3 | 28834.3 | 0.1396 |
| 3 | explore_B | 5 | 5 | 0 | 3 | 1870.8 | 1479.9 | 48533.5 | 0.1457 |
| 4 | explore_B | 6 | 6 | 0 | 3 | 1838.3 | 2172.1 | 59715.0 | 0.1107 |
| 5 | explore_B | 6 | 6 | 0 | 1 | 1834.4 | 2830.6 | 52964.1 | 0.0669 |
| 6 | mm | 6 | 6 | 0 | 3 | 1836.7 | 2718.9 | 52854.7 | 0.0221 |
| 7 | mm | 6 | 6 | 0 | 1 | 1836.4 | 2700.7 | 52836.2 | 0.0270 |
| 8 | mm | 6 | 6 | 0 | 3 | 1836.1 | 2691.6 | 52826.8 | 0.0260 |
| 9 | mm | 6 | 6 | 0 | 1 | 1836.0 | 2691.6 | 52826.6 | 0.0016 |
| 10 | mm | 6 | 6 | 0 | 0 | 1836.0 | 2691.6 | 52826.6 | 0.0000 |

## Phase 2 extraction: 8 branches

- `NW_B0` (NW, support=14)
- `NW_B1` (NW, support=4)
- `NW_B2` (NW, support=3)
- `NW_B3` (NW, support=1)
- `SW_B0` (SW, support=5)
- `SW_B1` (SW, support=1)
- `SW_B2` (SW, support=1)
- `SW_B3` (SW, support=1)
