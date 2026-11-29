# Experiment 1: Milestone 0 - KDFW 18R direct-flight pressure and pre-screen calibration

## Wave bank (inputs and selection)

- Curated days (seasonal catalog): 2025-11-19, 2025-12-17, 2026-01-14, 2026-02-18, 2026-03-18, 2026-04-15, 2026-05-13, 2026-06-17, 2026-07-15, 2026-08-12, 2026-09-16, 2026-10-14. 24 UTC files (each local day spans two). `2025-11-12` and `2025-11-13` are excluded (FAA flight reductions, see the catalog); the manifest lists every file with sha256.
- Windows built from the curated days: 461 (406 contain both NW and SW flights; 323 of those are naturally nominal).
- Windows are 900 s / at most 7 flights; entry points are projected radially onto a 38 NM circle (see `adsb/waves.py`), so geometry is real in bearing but not in range.
- **Bursts are synthetic in timing.** The 3 burst waves are the densest natural windows with entry times multiplied by 0.75 (time-compression, `select_benchmark_waves`). They are stress cases, not observed traffic. Their natural mean gaps are in the table.
- Nominal waves: 3 windows spread over the gap-sorted pool of NATURALLY nominal windows only (a wave labelled nominal is never a natural burst window). Every wave contains both NW and SW flights.

| Wave | Kind | Timing | Flights | NW/SW | Natural gap (s) | Used gap (s) | Label ok |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `burst_00_KDFW_18R_w012_burst` | burst | compressed x0.75 | 7 | 3/4 | 34.2 | 25.6 | yes |
| `burst_01_KDFW_18R_w134_burst` | burst | compressed x0.75 | 5 | 2/3 | 49.8 | 37.3 | yes |
| `burst_02_KDFW_18R_w020_burst` | burst | compressed x0.75 | 7 | 4/3 | 52.8 | 39.6 | yes |
| `nominal_00_KDFW_18R_w026_nominal` | nominal | natural timing | 7 | 3/4 | 95.0 | 95.0 | yes |
| `nominal_01_KDFW_18R_w144_nominal` | nominal | natural timing | 7 | 5/2 | 123.2 | 123.2 | yes |
| `nominal_02_KDFW_18R_w242_nominal` | nominal | natural timing | 6 | 3/3 | 146.8 | 146.8 | yes |

## Unperturbed direct-flight feasibility

FAF-spacing violations (time spacing at the FAF below the wake minimum) and 4D separation conflicts (horizontal/vertical, upstream) are separate columns.

| Wave | Kind | Feasible | Sim fail | Gate fail | Keep-out | FAF-spacing viol. | 4D sep. conflicts |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `burst_00_KDFW_18R_w012_burst` | burst | False | 0 | 0 | 0 | 6 | 3 |
| `burst_01_KDFW_18R_w134_burst` | burst | False | 0 | 0 | 0 | 2 | 0 |
| `burst_02_KDFW_18R_w020_burst` | burst | False | 0 | 0 | 0 | 5 | 1 |
| `nominal_00_KDFW_18R_w026_nominal` | nominal | False | 0 | 0 | 0 | 2 | 1 |
| `nominal_01_KDFW_18R_w144_nominal` | nominal | False | 0 | 0 | 0 | 4 | 1 |
| `nominal_02_KDFW_18R_w242_nominal` | nominal | False | 0 | 0 | 0 | 1 | 0 |

## Stage 1 pre-screen calibration (full Strangetide verification of every candidate)

Wave `nominal_00_KDFW_18R_w026_nominal` (nominal), leaders and slots taken from the free solution. Flights: the two NW and the two SW with the largest separation contention (slot minus nominal FAF time). Production settings: eta_tol 35 s, top_k 6, 36 candidates, hard floor = latest leader + wake spacing (the value the sequencer passes as `t_floor_s`). 'no leaders' repeats the same slot with an empty scheduled set (no floor), as in the old harness.

| Flight | Stream | Case | Slot-nom (s) | Floor-nom (s) | Cands | Stage-1 pass | True feasible | Feas. in Stage-1 | Feas. in top-K | False-rej. rate | False rej. by reason | Best feas. survives | Best feas. in top-K | Signed ETA err (s) | Abs. ETA err (s) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `a32bf3-1763587007` | NW | leaders+floor | 0.0 | -66.6 | 36 | 22 | 33 | 22 | 6 | 0.33 | late:11 | True | True | -2.7 | 3.0 |
| `a32bf3-1763587007` | NW | no leaders | 0.0 | n/a | 36 | 22 | 33 | 22 | 6 | 0.33 | late:11 | True | True | -2.7 | 3.0 |
| `a704f9-1763587331` | NW | leaders+floor | 0.0 | -56.5 | 36 | 23 | 33 | 23 | 6 | 0.30 | late:10 | True | True | -0.1 | 1.2 |
| `a704f9-1763587331` | NW | no leaders | 0.0 | n/a | 36 | 23 | 33 | 23 | 6 | 0.30 | late:10 | True | True | -0.1 | 1.2 |
| `a9af3e-1763587207` | SW | leaders+floor | 72.7 | 72.7 | 36 | 9 | 6 | 2 | 1 | 0.67 | late:4 | True | True | 0.7 | 4.9 |
| `a9af3e-1763587207` | SW | no leaders | 72.7 | n/a | 36 | 29 | 20 | 16 | 6 | 0.20 | late:4 | True | True | 0.7 | 4.9 |
| `ab34a7-1763587118` | SW | leaders+floor | 4.8 | 4.8 | 36 | 19 | 16 | 7 | 0 | 0.56 | late:9 | True | False | 4.3 | 4.7 |
| `ab34a7-1763587118` | SW | no leaders | 4.8 | n/a | 36 | 20 | 26 | 17 | 5 | 0.35 | late:9 | True | True | 4.3 | 4.7 |

Pooled over the 4 production-equivalent (leaders+floor) cases: 88 truly feasible candidates, 54 survive Stage 1, 13 are inside the top-6; false-rejection rate 0.39. Signed ETA error is estimate minus simulated FAF time; 'best feas.' is the truly feasible candidate with the lowest real cost. Four flights from one wave: a small sample, not a certification of the filter.
