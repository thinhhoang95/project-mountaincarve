# Experiment 3: Robustness, one factor at a time (Codex H10, Gemini M13)

Three Phase 1 + extraction runs with identical budgets (`Phase1Config(explore_iters=4, mm_iters=5, lam_final=12)`, the same sequencer setting, the same waves, the same pruning/replay config). The baseline is the regularized Phase 1 run of exp02. Each variant changes exactly ONE factor.

| Run | Changed factor | MM status | MM cohort | Excluded waves | MM monotone | MM updates accepted | Branches | Chart-only complete | Complete waves | Wall (s) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| baseline | grid origin (-60,-60) NM, seed 0 | subset | 5/6 | burst_00/w012 | True | 0 | 5 | 5/6 | burst_01/w134, burst_02/w020, nominal_00/w026, nominal_01/w144, nominal_02/w242 | 114 |
| shifted_origin_only | grid origin shifted by (+1, +1) NM; seed 0 | subset | 5/6 | burst_00/w012 | True | 1 | 5 | 5/6 | burst_01/w134, burst_02/w020, nominal_00/w026, nominal_01/w144, nominal_02/w242 | 156 |
| seed_only | original grid; sequencer seed 7 | subset | 5/6 | burst_00/w012 | True | 2 | 6 | 5/6 | burst_01/w134, burst_02/w020, nominal_00/w026, nominal_01/w144, nominal_02/w242 | 153 |

## Geometry: baseline vs `shifted_origin_only`

Mean / max closest-point distance (NM) from each branch polyline to the nearest same-stream branch of the other chart (RF arcs sampled every 0.25 NM).

Baseline branches -> variant:

| Baseline branch | Stream | Support | Nearest variant branch | Mean (NM) | Max (NM) |
| :--- | :---: | :---: | :---: | :---: | :---: |
| `NW_B0` | NW | 13 | NW_B0 | 0.00 | 0.00 |
| `NW_B1` | NW | 2 | NW_B1 | 0.00 | 0.00 |
| `NW_B3` | NW | 1 | NW_B0 | 0.90 | 2.09 |
| `SW_B0` | SW | 11 | SW_B0 | 0.44 | 1.39 |
| `SW_B1` | SW | 4 | SW_B1 | 2.15 | 3.30 |

Variant branches -> baseline (a branch with a large distance has no counterpart):

| Variant branch | Stream | Support | Nearest baseline branch | Mean (NM) | Max (NM) |
| :--- | :---: | :---: | :---: | :---: | :---: |
| `NW_B0` | NW | 13 | NW_B0 | 0.00 | 0.00 |
| `NW_B1` | NW | 2 | NW_B1 | 0.00 | 0.00 |
| `NW_B2` | NW | 1 | NW_B3 | 5.65 | 16.72 |
| `SW_B0` | SW | 12 | SW_B0 | 0.40 | 0.83 |
| `SW_B1` | SW | 2 | SW_B1 | 0.98 | 3.04 |

## Geometry: baseline vs `seed_only`

Mean / max closest-point distance (NM) from each branch polyline to the nearest same-stream branch of the other chart (RF arcs sampled every 0.25 NM).

Baseline branches -> variant:

| Baseline branch | Stream | Support | Nearest variant branch | Mean (NM) | Max (NM) |
| :--- | :---: | :---: | :---: | :---: | :---: |
| `NW_B0` | NW | 13 | NW_B0 | 0.00 | 0.00 |
| `NW_B1` | NW | 2 | NW_B2 | 0.00 | 0.00 |
| `NW_B3` | NW | 1 | NW_B3 | 0.00 | 0.00 |
| `SW_B0` | SW | 11 | SW_B0 | 1.28 | 4.32 |
| `SW_B1` | SW | 4 | SW_B1 | 1.99 | 4.54 |

Variant branches -> baseline (a branch with a large distance has no counterpart):

| Variant branch | Stream | Support | Nearest baseline branch | Mean (NM) | Max (NM) |
| :--- | :---: | :---: | :---: | :---: | :---: |
| `NW_B0` | NW | 12 | NW_B0 | 0.00 | 0.00 |
| `NW_B1` | NW | 2 | NW_B3 | 1.71 | 8.29 |
| `NW_B2` | NW | 2 | NW_B1 | 0.00 | 0.00 |
| `NW_B3` | NW | 1 | NW_B3 | 0.00 | 0.00 |
| `SW_B0` | SW | 10 | SW_B0 | 0.92 | 5.02 |
| `SW_B1` | SW | 3 | SW_B1 | 1.06 | 2.93 |

## What changed in each run

- `shifted_origin_only`: only the grid origin moved by half a cell in x and y. Cell membership, occupancy, penalty and extraction clustering inputs change; trajectories of the same waves are re-searched from scratch (the Phase 1 loop is stochastic in the motif archive and exploration).
- `seed_only`: only the sequencer seed changed (0 -> 7); same grid.
- Sample size is tiny (one bank, one seed per variant): differences between runs indicate sensitivity but no confidence interval can be given.

