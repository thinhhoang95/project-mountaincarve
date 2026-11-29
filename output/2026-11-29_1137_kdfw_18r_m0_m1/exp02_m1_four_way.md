# Experiment 2: Milestone 1 — Four-Way Paired Comparison on KDFW 18R ADS-B Waves

- Waves: 6 (3 burst, 3 nominal); mutually feasible paired waves across all policies: **2/6**.
- Phase 1 Stage 2 Fixed-Objective MM monotone: **True** (wall: 55.2s; free: 13.6s; extraction: 2.2s).
- Extracted branches: **3** (`NW_B0, NW_B2, SW_B0`).
- Polish improvements: 1 in 12 evals (complete waves: 3 -> 3).

## Primary Gate: Completion & Separate Off-Chart / Incomplete Reporting (§3.2, §6 M1)

| Policy | Complete (Primary) | Incomplete | Fallback-Recovered Waves | Off-Chart Flights | Branches |
| :--- | :---: | :---: | :---: | :---: | :---: |
| Free (lambda=0) | 5/6 | 1 | 0 | 0 | - |
| Phase 1 MM (lambda=12) | 3/6 | 3 | 0 | 0 | - |
| Phase 2 Chart (turn_in_node) | 3/6 | 3 | 2 | 14 | 3 |
| Phase 2 Chart (turn_in_distance) | 3/6 | 3 | 2 | 14 | 3 |
| Phase 2 Polished (turn_in_node) | 3/6 | 3 | 2 | 14 | 3 |
| Hand-Designed Merge (turn_in_node) | 3/6 | 3 | 2 | 14 | 4 |

## Paired Operational & Upstream Consolidation Metrics (Mutually Feasible Set: 2 Waves)

| Policy | Mean Fuel (kg) | Mean Delay (s) | p90 Delay (s) | Max Delay (s) | Upstream Cells | Eff. Cells (1/HHI) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| Free (lambda=0) | 1080.6 | 15.9 | 30.1 | 164.6 | 169 | 88.0 |
| Phase 1 MM (lambda=12) | 1081.5 | 17.4 | 52.6 | 142.6 | 169 | 82.5 |
| Phase 2 Chart (turn_in_node) | 1052.7 | 24.1 | 62.7 | 232.4 | 163 | 75.3 |
| Phase 2 Chart (turn_in_distance) | 967.5 | 26.2 | 89.5 | 151.0 | 141 | 67.8 |
| Phase 2 Polished (turn_in_node) | 1053.1 | 27.4 | 63.7 | 249.6 | 169 | 77.3 |
| Hand-Designed Merge (turn_in_node) | 1180.1 | 48.5 | 72.3 | 184.1 | 130 | 53.6 |

## Phase 1 Outer Loop History

| Iter | Stage | Eval | Feas | Infeas | Updates | Mean J_ops | Penalty | Total Obj | Rel dRho | Motifs |
| :---: | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| 0 | explore_A | 4 | 2 | 2 | 2 | 2161.2 | 0.0 | 2161.2 | 1.0000 | 8 |
| 1 | explore_B | 5 | 2 | 3 | 2 | 2097.5 | 34475.3 | 36572.7 | 0.0331 | 9 |
| 2 | explore_B | 5 | 2 | 3 | 2 | 2173.9 | 55495.0 | 57668.9 | 0.0848 | 11 |
| 3 | explore_B | 6 | 3 | 3 | 3 | 2094.9 | 51026.7 | 53121.6 | 0.1681 | 13 |
| 4 | mm | 3 | 3 | 3 | 1 | 2094.1 | 50935.0 | 53029.2 | 0.0069 | 13 |
| 5 | mm | 3 | 3 | 3 | 0 | 2094.1 | 50935.0 | 53029.2 | 0.0000 | 13 |

## Replay-Gated Pruning Log (§4.2)

- `NW_B1` (NW, support=1): pruned=True — pruned: replay feasible with +0.0% ops cost change
- `NW_B2` (NW, support=1): pruned=False — kept: removing branch causes chart-only wave infeasibility
- `SW_B1` (SW, support=1): pruned=True — pruned: replay feasible with +0.0% ops cost change
