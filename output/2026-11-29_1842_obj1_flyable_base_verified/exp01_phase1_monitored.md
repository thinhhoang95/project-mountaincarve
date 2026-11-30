# Experiment 1: Monitored Phase 1 on KDFW 18R (2026-11-29_1842)

- Waves: 4 (2 nominal, 2 burst requested), max 6 flights per wave; wall 65.3 s.
- Phase 1: explore_iters=4, mm_iters=4, lam_final=12.0; sequencer beam=2, candidates=28, top_k=5, seed=0.
- MM status: `subset`, monotone: **True**.
- Monitor run dir: `monitor/phase1/` (view with `uv run python -m mountaincarve.monitor`).

## Incomplete / infeasible waves (reported separately)

- Excluded from the MM cohort: burst_00_KDFW_18R_w023_burst

## Outer loop history (feasible cohort only for fuel / delay terms)

| Iter | Stage | Eval | Feas | Infeas | Updates | Mean J_ops | Penalty excess | Total Obj | Rel dRho |
| :---: | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| 0 | explore_A | 4 | 3 | 1 | 3 | 1652.4 | 0.0 | 1652.4 | 1.0000 |
| 1 | explore_B | 4 | 3 | 1 | 3 | 1657.4 | 964.3 | 35963.0 | 0.0323 |
| 2 | explore_B | 4 | 3 | 1 | 3 | 1657.4 | 1792.5 | 56824.1 | 0.0194 |
| 3 | explore_B | 4 | 3 | 1 | 3 | 1657.6 | 2236.8 | 52193.4 | 0.0126 |
| 4 | mm | 3 | 3 | 0 | 1 | 1644.4 | 2217.2 | 52160.7 | 0.0028 |
| 5 | mm | 3 | 3 | 0 | 0 | 1644.4 | 2217.2 | 52160.7 | 0.0000 |

## Phase 2 extraction: 6 branches

- `NW_B0` (NW, support=10)
- `NW_B2` (NW, support=1)
- `NW_B3` (NW, support=1)
- `SW_B0` (SW, support=2)
- `SW_B1` (SW, support=1)
- `SW_B2` (SW, support=1)

The 1240 and 1741 benchmarks completed 3/4 and 2/4 waves respectively. This version completed 3/4 with one MM update. Phase 1 recorded zero off-chart interventions. This stage ran extraction only. The [40-wave base audit](../2026-11-29_1837_obj1_flyable_base/exp02_base_verification.md) gives individual flight and cell-overlap results.

The configured suite passed 222 tests (14 optional ADS-B tests deselected). The legacy JOIN-lead test now checks the actual RF endpoint, radius normal and requested final distance. All calibration and separation thresholds were retained.
