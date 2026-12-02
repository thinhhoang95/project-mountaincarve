# Multi-Entry & Multi-Runway Gradual Scaling Batch (2026-12-02_1239)

Gradual scaling on real KDFW ADS-B waves with all 4 corner-post entry points (`NW`, `SW`, `NE`, `SE`) active simultaneously.
Multi-runway parallel configs use the KDFW-specific FAA simultaneous independent parallel final separation rule (`independent_parallel_sep_nm = 0.71` NM ≈ 4,300 ft once both aircraft are established on distinct parallel finals; standard 3 NM / 1,000 ft everywhere else including turn-on; per-runway FAF wake time spacing and per-runway CPS).
Incomplete/infeasible waves and off-chart interventions are reported separately from fuel, delay, and `J_ops` metrics (plan §3.2).

## 1. Completion, Structure & Validation Summary

| Rung | Report | Wall (s) | P1 Feas (MM Mono) | Branches (Sing / Unass) | Cross Viols (Raw -> Dec) | In-Sample Complete | Held-Out Complete (Dec vs Hand, Off-chart) |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| Rung 3: KDFW South Triple Parallels (18R + 17C + 17L, all 4 entries) | [exp01_south_triple.md](exp01_south_triple.md) | 1295.0 | 14/14 (True) | 21 (7 / 13) | 52 -> **26** | 12/14 | **15/16** (off=0) vs Hand 13/16 |
| Rung 4: KDFW North Dual Parallels (36L + 35C, all 4 entries) | [exp02_north_dual.md](exp02_north_dual.md) | 665.8 | 14/14 (True) | 16 (5 / 0) | 38 -> **13** | 10/14 | **12/16** (off=0) vs Hand 14/16 |
| Rung 5: KDFW North Triple Parallels (36L + 35C + 35R, all 4 entries) | [exp03_north_triple.md](exp03_north_triple.md) | 1519.2 | 14/14 (True) | 21 (8 / 0) | 74 -> **37** | 14/14 | **13/16** (off=0) vs Hand 12/16 |

## 2. Held-Out Operational Quality (Completed Waves Only, Deconflicted Extracted vs Hand Baseline)

| Rung | Extracted Complete | Fuel/Flight (kg) | Mean Delay (s) | Mean `J_ops` | Crossings/Wave | Hand Complete | Hand Mean `J_ops` |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `south_triple` | 15/16 | 146.0 | 112.0 | 3488.4 | 8.7 | 13/16 | 4954.1 |
| `north_dual` | 12/16 | 147.5 | 98.0 | 2672.3 | 7.9 | 14/16 | 4151.2 |
| `north_triple` | 13/16 | 161.6 | 124.5 | 3819.6 | 8.4 | 12/16 | 5341.6 |
