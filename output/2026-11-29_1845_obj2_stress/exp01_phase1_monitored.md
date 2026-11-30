# Experiment 1: Monitored Phase 1 on KDFW 18R (2026-11-29_1845)

- Waves: 8 (4 nominal, 4 burst requested), max 6 flights per wave; wall 86.5 s.
- Phase 1: explore_iters=2, mm_iters=2, lam_final=12.0; sequencer beam=2, candidates=28, top_k=5, seed=0.
- MM status: `full_bank`, monotone: **True**.
- Monitor run dir: `monitor/phase1/` (view with `uv run python -m mountaincarve.monitor`).

## Incomplete / infeasible waves (reported separately)

- Excluded from the MM cohort: none

## Outer loop history (feasible cohort only for fuel / delay terms)

| Iter | Stage | Eval | Feas | Infeas | Updates | Mean J_ops | Penalty excess | Total Obj | Rel dRho |
| :---: | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| 0 | explore_A | 4 | 4 | 0 | 4 | 2300.0 | 0.0 | 2300.0 | 1.0000 |
| 1 | explore_B | 8 | 8 | 0 | 8 | 2061.8 | 3085.0 | 53445.9 | 0.1521 |
| 2 | mm | 8 | 8 | 0 | 2 | 2040.8 | 2874.0 | 53213.9 | 0.0136 |
| 3 | mm | 8 | 8 | 0 | 3 | 2005.4 | 2872.3 | 53176.8 | 0.0350 |

## Phase 2 extraction: 8 branches

- `NW_B0` (NW, support=13)
- `NW_B1` (NW, support=3)
- `NW_B2` (NW, support=2)
- `NW_B3` (NW, support=2)
- `SW_B0` (SW, support=10)
- `SW_B1` (SW, support=6)
- `SW_B2` (SW, support=2)
- `SW_B3` (SW, support=2)

All eight waves completed, including all four compressed bursts. Two MM iterations accepted five updates. Phase 1 had zero off-chart interventions. Extraction was run without a separate chart-only coverage assessment. The configured suite passed 222 tests; both additional structural composition and whole-wave incumbent regressions passed individually.
