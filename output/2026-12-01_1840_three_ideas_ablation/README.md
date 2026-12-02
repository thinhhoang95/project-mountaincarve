# Three Improvement Ideas Ablation (KDFW 18R, 2026-12-01)

Controlled single-factor ablation against the `2026-11-30_1726_intercept_reuse_56x22_priced` baseline.
Every experiment is evaluated on the **exact same 20-wave disjoint held-out test set** (10 nominal + 10 burst; zero overlap with any 6-wave or 14-wave training set),
both before (**Raw**) and after (**Deconflicted**, Idea 3b) Phase 2 altitude-window deconfliction.
Incomplete/infeasible waves and off-chart interventions are reported separately from fuel, delay, and `J_ops` metrics.

## 1. Completion, Chart Structure & Validation (Raw Merge-Tree)

| Experiment | Report | Wall (s) | P1 Feas | Branches (Singletons / Unassigned) | Crossing Findings | In-sample Complete (Off-chart) | Held-out 20 Complete (Nom / Burst, Off-chart) |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| Baseline (6w, exp=10, w_cross=40) | [exp00_baseline.md](exp00_baseline.md) | 391.9 | 6/6 | 7 (1 / 1) | 4 | 3/6 (0) | **19/20** (10/10 N, 9/10 B, 0 off) |
| Idea 1: More waves (14w: 7N+7B) | [exp01_more_waves_14.md](exp01_more_waves_14.md) | 806.1 | 14/14 | 8 (2 / 2) | 7 | 12/14 (0) | **20/20** (10/10 N, 10/10 B, 0 off) |
| Idea 2: Longer explore (exp=14) | [exp02_explore_iters_14.md](exp02_explore_iters_14.md) | 326.3 | 6/6 | 8 (3 / 0) | 1 | 4/6 (0) | **19/20** (10/10 N, 9/10 B, 0 off) |
| Idea 3a: Higher w_cross (150) | [exp03_wcross_150.md](exp03_wcross_150.md) | 895.9 | 6/6 | 8 (1 / 1) | 4 | 3/6 (0) | **17/20** (9/10 N, 8/10 B, 0 off) |

## 2. Operational Quality on Held-Out 20 (Completed Waves Only, Raw)

| Experiment | Completed Waves | Mean Fuel (kg) | Mean Delay (s) | Mean `J_ops` | In-Wave Crossings (Total / Per Wave) |
| :--- | :---: | :---: | :---: | :---: | :---: |
| Baseline (6w, exp=10, w_cross=40) | 19/20 | 735.2 | 281.7 | 1606.1 | 213 (11.2/w) |
| Idea 1: More waves (14w: 7N+7B) | 20/20 | 721.4 | 273.9 | 1396.3 | 132 (6.6/w) |
| Idea 2: Longer explore (exp=14) | 19/20 | 704.8 | 253.3 | 1619.5 | 254 (13.4/w) |
| Idea 3a: Higher w_cross (150) | 17/20 | 744.6 | 287.7 | 1533.7 | 152 (8.9/w) |

## 3. Effect of Phase 2 Altitude-Window Deconfliction (Idea 3b)

| Experiment | Crossing Findings (Raw -> Dec) | Alt-Constrained Waypoints | In-sample Complete (Raw -> Dec) | Held-out 20 Complete (Raw -> Dec) | Held-out Mean `J_ops` (Raw -> Dec) | Held-out Crossings/Wave (Raw -> Dec) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| Baseline (6w, exp=10, w_cross=40) | 4 -> **0** | 4 | 3/6 -> 4/6 | 19/20 -> **19/20** | 1606.1 -> 1609.9 | 11.2 -> 11.5 |
| Idea 1: More waves (14w: 7N+7B) | 7 -> **0** | 5 | 12/14 -> 13/14 | 20/20 -> **20/20** | 1396.3 -> 1563.7 | 6.6 -> 6.5 |
| Idea 2: Longer explore (exp=14) | 1 -> **1** | 1 | 4/6 -> 3/6 | 19/20 -> **19/20** | 1619.5 -> 2036.9 | 13.4 -> 11.2 |
| Idea 3a: Higher w_cross (150) | 4 -> **1** | 2 | 3/6 -> 3/6 | 17/20 -> **17/20** | 1533.7 -> 1533.8 | 8.9 -> 8.9 |
