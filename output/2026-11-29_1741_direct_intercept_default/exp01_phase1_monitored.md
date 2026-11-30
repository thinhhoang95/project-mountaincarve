# Experiment 1: Monitored Phase 1 on KDFW 18R (2026-11-29_1741)

- Waves: 4 (2 nominal, 2 burst requested), max 6 flights per wave; wall 60.9 s.
- Phase 1: explore_iters=4, mm_iters=4, lam_final=12.0; sequencer beam=2, candidates=28, top_k=5, seed=0.
- MM status: `subset`, monotone: **True**.
- Monitor run dir: `monitor/phase1/` (view with `uv run python -m mountaincarve.monitor`).

## Incomplete / infeasible waves (reported separately)

- Excluded from the MM cohort: burst_00_KDFW_18R_w023_burst, burst_01_KDFW_18R_w038_burst

## Outer loop history (feasible cohort only for fuel / delay terms)

| Iter | Stage | Eval | Feas | Infeas | Updates | Mean J_ops | Penalty excess | Total Obj | Rel dRho |
| :---: | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| 0 | explore_A | 4 | 2 | 2 | 2 | 1469.7 | 0.0 | 1469.7 | 1.0000 |
| 1 | explore_B | 4 | 1 | 3 | 1 | 1322.4 | 877.1 | 35540.8 | 0.2592 |
| 2 | explore_B | 4 | 2 | 2 | 2 | 1357.8 | 1602.4 | 56334.3 | 0.1612 |
| 3 | explore_B | 4 | 2 | 2 | 2 | 1360.1 | 1974.7 | 51634.0 | 0.0946 |
| 4 | mm | 2 | 2 | 0 | 1 | 1317.6 | 1837.3 | 51454.0 | 0.1368 |
| 5 | mm | 2 | 2 | 0 | 0 | 1317.6 | 1837.3 | 51454.0 | 0.0000 |

## Phase 2 extraction: 4 branches

- `NW_B0` (NW, support=8)
- `NW_B2` (NW, support=1)
- `SW_B0` (SW, support=1)
- `SW_B1` (SW, support=1)

## Change under test: default route flies straight to the intercept point

The zero-token route is now entry -> INTC -> JOIN -> FAF from every entry. The old downwind/base waypoint for south entries is gone (`inner/simulator.py::build_edit_geometry`). Baseline: [2026-11-29_1240_phase1_monitor_smoke](../2026-11-29_1240_phase1_monitor_smoke/README.md), same waves and settings.

Default-route flyability over all 232 flights of the first 40 KDFW 18R waves (zero tokens, 4 NM join):

| Entry | Join | Strangetide feasible, old (downwind/base) | New (direct to INTC) | Largest turn, new |
| :--- | :---: | :---: | :---: | :---: |
| NW | 30 deg | 129/130 | 129/130 (unchanged) | ~34 deg |
| SW | 30 deg | 102/102 | 40/102 | 122-126 deg |
| SW | 20 deg | 102/102 | 0/102 | 132-135 deg |

The failing SW routes reach the gate within its altitude/speed windows. They fail Strangetide's hard `route.corridor` constraint: the fly-by turn at INTC swings about 1 NM wide.

What the optimizer did (final incumbents vs the baseline):

- **SW flights in the feasible waves now carry edits.** In w008 the SW flight uses `ARC R3.5 -60deg@20s`. In w014 it started on a longer join (9 NM). In explore_B iteration 2 (lambda=8) it switched to `VEC +45deg/8nm@15s | JOIN 11nm`, a westward offset before the intercept. In the baseline these flights mostly flew the built-in downwind with no edits.
- **More movement than the baseline:**
  - w014 changed two flights in explore_B iteration 2;
  - MM accepted 1 update (w008, an NW flight: `VEC -60deg/4nm`) and ran 2 iterations; the baseline accepted 0 and stopped after 1.
- **Incomplete / infeasible:** both burst waves (w023, w038) stayed infeasible in every iteration and in the retry passes ("missing 6 flights"). In the baseline, w038 became feasible in a retry pass. The MM cohort shrank from 3 waves to 2.
- **Tests:**
  - `test_pipeline_kdfw` now fails at `len(p1.mm_wave_ids) >= 2` (1 wave);
  - `test_prescreen` SW calibration fails with a mean ETA error of 10.46 s against a 10 s limit;
  - both pass on the old default.
