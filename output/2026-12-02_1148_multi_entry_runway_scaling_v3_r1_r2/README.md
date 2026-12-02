# Multi-Entry & Multi-Runway Gradual Scaling Batch (2026-12-02_1148)

Gradual scaling on real KDFW ADS-B waves with all 4 corner-post entry points (`NW`, `SW`, `NE`, `SE`) active simultaneously.
Multi-runway parallel configs use the KDFW-specific FAA simultaneous independent parallel final separation rule (`independent_parallel_sep_nm = 0.71` NM ≈ 4,300 ft once both aircraft are established on distinct parallel finals; standard 3 NM / 1,000 ft everywhere else including turn-on; per-runway FAF wake time spacing and per-runway CPS).
Incomplete/infeasible waves and off-chart interventions are reported separately from fuel, delay, and `J_ops` metrics (plan §3.2).

## 1. Completion, Structure & Validation Summary

| Rung | Report | Wall (s) | P1 Feas (MM Mono) | Branches (Sing / Unass) | Cross Viols (Raw -> Dec) | In-Sample Complete | Held-Out Complete (Dec vs Hand, Off-chart) |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| Rung 1: KDFW 18R (1 runway, all 4 entries NW/SW/NE/SE) | [exp01_18r_4entry.md](exp01_18r_4entry.md) | 286.0 | 14/14 (True) | 12 (4 / 4) | 11 -> **8** | 12/14 | **13/16** (off=0) vs Hand 15/16 |
| Rung 2: KDFW South Dual Parallels (18R + 17C, all 4 entries) | [exp02_south_dual.md](exp02_south_dual.md) | 541.7 | 14/14 (True) | 18 (6 / 8) | 50 -> **29** | 14/14 | **15/16** (off=0) vs Hand 15/16 |

## 2. Held-Out Operational Quality (Completed Waves Only, Deconflicted Extracted vs Hand Baseline)

| Rung | Extracted Complete | Fuel/Flight (kg) | Mean Delay (s) | Mean `J_ops` | Crossings/Wave | Hand Complete | Hand Mean `J_ops` |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `18r_4entry` | 13/16 | 126.4 | 48.4 | 1440.7 | 6.2 | 15/16 | 2846.6 |
| `south_dual` | 15/16 | 138.0 | 72.1 | 2315.5 | 8.7 | 15/16 | 3709.8 |
