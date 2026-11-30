# Experiment 1: Monitored Phase 1 on KDFW 18R (2026-11-29_1845)

- Waves: 4 (2 nominal, 2 burst requested), max 6 flights per wave; wall 62.8 s.
- Phase 1: explore_iters=4, mm_iters=4, lam_final=12.0; sequencer beam=2, candidates=28, top_k=5, seed=0.
- MM status: `full_bank`, monotone: **True**.
- Monitor run dir: `monitor/phase1/` (view with `uv run python -m mountaincarve.monitor`).

## Incomplete / infeasible waves (reported separately)

- Excluded from the MM cohort: none

## Outer loop history (feasible cohort only for fuel / delay terms)

| Iter | Stage | Eval | Feas | Infeas | Updates | Mean J_ops | Penalty excess | Total Obj | Rel dRho |
| :---: | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| 0 | explore_A | 4 | 4 | 0 | 4 | 1941.4 | 0.0 | 1941.4 | 1.0000 |
| 1 | explore_B | 4 | 4 | 0 | 4 | 1822.4 | 995.8 | 36159.5 | 0.2290 |
| 2 | explore_B | 4 | 4 | 0 | 4 | 1822.4 | 1902.9 | 57099.5 | 0.1383 |
| 3 | explore_B | 4 | 4 | 0 | 4 | 1822.4 | 2714.2 | 52835.6 | 0.0833 |
| 4 | mm | 4 | 4 | 0 | 0 | 1822.4 | 2565.6 | 52687.0 | 0.0000 |

## Phase 2 extraction: 7 branches

- `NW_B0` (NW, support=9)
- `NW_B2` (NW, support=1)
- `NW_B3` (NW, support=1)
- `SW_B0` (SW, support=3)
- `SW_B1` (SW, support=1)
- `SW_B2` (SW, support=1)
- `SW_B3` (SW, support=1)

All four waves completed, including w023 and w038. The 1240 and 1741 comparisons completed three and two respectively. At this stage the four-wave MM accepted zero updates. Phase 1 had zero off-chart interventions. Extraction was run without a separate chart-only coverage assessment. The configured suite passed 222 tests; both additional structural composition and whole-wave incumbent regressions passed individually.
