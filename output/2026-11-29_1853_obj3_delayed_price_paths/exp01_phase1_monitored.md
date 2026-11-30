# Experiment 1: Monitored Phase 1 on KDFW 18R (2026-11-29_1853)

- Waves: 6 (3 nominal, 3 burst requested), max 6 flights per wave; wall 150.4 s.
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
| 2 | explore_B | 4 | 4 | 0 | 2 | 1850.6 | 769.5 | 28829.1 | 0.1498 |
| 3 | explore_B | 5 | 5 | 0 | 2 | 1849.1 | 1474.5 | 48506.3 | 0.1091 |
| 4 | explore_B | 6 | 6 | 0 | 3 | 1794.8 | 2162.8 | 59662.2 | 0.1041 |
| 5 | explore_B | 6 | 6 | 0 | 5 | 1804.2 | 2842.0 | 52945.3 | 0.0580 |
| 6 | mm | 6 | 6 | 0 | 2 | 1802.5 | 2737.6 | 52839.2 | 0.0084 |
| 7 | mm | 6 | 6 | 0 | 2 | 1800.1 | 2727.8 | 52827.0 | 0.0352 |
| 8 | mm | 6 | 6 | 0 | 2 | 1799.9 | 2727.0 | 52826.0 | 0.0020 |
| 9 | mm | 6 | 6 | 0 | 2 | 1805.0 | 2685.9 | 52790.0 | 0.0646 |
| 10 | mm | 6 | 6 | 0 | 2 | 1808.9 | 2621.6 | 52729.6 | 0.0898 |
| 11 | mm | 6 | 6 | 0 | 1 | 1809.1 | 2621.2 | 52729.4 | 0.0014 |

## Phase 2 extraction: 7 branches

- `NW_B0` (NW, support=13)
- `NW_B1` (NW, support=4)
- `NW_B2` (NW, support=3)
- `SW_B0` (SW, support=7)
- `SW_B1` (SW, support=1)
- `SW_B2` (SW, support=1)
- `SW_B3` (SW, support=1)
