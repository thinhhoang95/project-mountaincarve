# Experiment 1: Monitored Phase 1 on KDFW 18R (2026-11-29_1240)

- Waves: 4 (2 nominal, 2 burst requested), max 6 flights per wave; wall 45.1 s.
- Phase 1: explore_iters=4, mm_iters=3, lam_final=12.0; sequencer beam=2, candidates=28, top_k=5, seed=0.
- MM status: `subset`, monotone: **True**.
- Monitor run dir: `monitor/phase1/` (view with `uv run python -m mountaincarve.monitor`).

## Incomplete / infeasible waves (reported separately)

- Excluded from the MM cohort: burst_00_KDFW_18R_w023_burst

## Outer loop history (feasible cohort only for fuel / delay terms)

| Iter | Stage | Eval | Feas | Infeas | Updates | Mean J_ops | Penalty excess | Total Obj | Rel dRho |
| :---: | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| 0 | explore_A | 4 | 2 | 2 | 2 | 1358.9 | 0.0 | 1358.9 | 1.0000 |
| 1 | explore_B | 4 | 2 | 2 | 2 | 1300.4 | 884.5 | 35526.2 | 0.0627 |
| 2 | explore_B | 4 | 2 | 2 | 2 | 1370.5 | 1559.2 | 56303.8 | 0.0823 |
| 3 | explore_B | 4 | 2 | 2 | 2 | 1349.0 | 1830.8 | 51478.9 | 0.0519 |
| 4 | mm | 3 | 3 | 0 | 0 | 1721.7 | 2287.7 | 52308.5 | 0.0000 |

## Phase 2 extraction: 7 branches

- `NW_B0` (NW, support=8)
- `NW_B1` (NW, support=3)
- `NW_B2` (NW, support=1)
- `NW_B3` (NW, support=1)
- `SW_B0` (SW, support=2)
- `SW_B1` (SW, support=1)
- `SW_B2` (SW, support=1)
