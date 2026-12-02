# Experiment 1: Monitored Phase 1 on KDFW 18R (2026-12-02_0929)

- Waves: 4 (2 nominal, 2 burst requested), max 6 flights per wave; wall 23.6 s.
- Phase 1: explore_iters=2, mm_iters=2, lam_final=12.0; sequencer beam=2, candidates=56, top_k=5, seed=0.
- MM status: `full_bank`, monotone: **True**.
- Monitor run dir: `monitor/phase1/` (view with `uv run python -m mountaincarve.monitor`).

## Incomplete / infeasible waves (reported separately)

- Phase 1 off-chart interventions 0.
- Excluded from the MM cohort: none

## Outer loop history (feasible cohort only for fuel / delay terms)

| Iter | Stage | Eval | Feas | Infeas | Updates | Mean J_ops | Penalty excess | Total Obj | Rel dRho |
| :---: | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| 0 | explore_A | 4 | 4 | 0 | 4 | 1756.6 | 0.0 | 1756.6 | 1.0000 |
| 1 | explore_B | 4 | 4 | 0 | 0 | 1756.6 | 2230.4 | 14720.2 | 0.0000 |
| 2 | mm | 4 | 4 | 0 | 2 | 1759.2 | 2173.7 | 14666.1 | 0.0749 |
| 3 | mm | 4 | 4 | 0 | 2 | 1757.8 | 2140.0 | 14630.9 | 0.0520 |
