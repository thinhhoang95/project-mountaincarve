# Experiment 1: Monitored Phase 1 on KDFW 18R (2026-11-29_1837)

- Waves: 4 (2 nominal, 2 burst requested), max 6 flights per wave; wall 52.6 s.
- Phase 1: explore_iters=4, mm_iters=4, lam_final=12.0; sequencer beam=2, candidates=28, top_k=5, seed=0.
- MM status: `subset`, monotone: **True**.
- Monitor run dir: `monitor/phase1/` (view with `uv run python -m mountaincarve.monitor`).

## Incomplete / infeasible waves (reported separately)

- Excluded from the MM cohort: burst_00_KDFW_18R_w023_burst

## Outer loop history (feasible cohort only for fuel / delay terms)

| Iter | Stage | Eval | Feas | Infeas | Updates | Mean J_ops | Penalty excess | Total Obj | Rel dRho |
| :---: | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| 0 | explore_A | 4 | 2 | 2 | 2 | 1207.0 | 0.0 | 1207.0 | 1.0000 |
| 1 | explore_B | 4 | 3 | 1 | 3 | 1708.2 | 906.6 | 35956.1 | 0.1908 |
| 2 | explore_B | 4 | 3 | 1 | 3 | 1721.9 | 1717.3 | 56813.3 | 0.1122 |
| 3 | explore_B | 4 | 3 | 1 | 3 | 1748.4 | 2191.8 | 52239.3 | 0.0775 |
| 4 | mm | 3 | 3 | 0 | 0 | 1660.8 | 2234.0 | 52193.9 | 0.0000 |

## Phase 2 extraction: 6 branches

- `NW_B0` (NW, support=9)
- `NW_B1` (NW, support=4)
- `NW_B2` (NW, support=1)
- `SW_B0` (SW, support=2)
- `SW_B1` (SW, support=1)
- `SW_B2` (SW, support=1)

The 1240 and 1741 runs completed 3/4 and 2/4 waves. This first tangent-route run completed 3/4. Phase 1 had zero off-chart interventions. The full suite had two failures (the SW ETA calibration and the hand-chart entry turn), both fixed in the next recorded run.
