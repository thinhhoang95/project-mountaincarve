# Multi-Entry & Multi-Runway Gradual Scaling Batch (2026-12-02_0750)

Gradual scaling on real KDFW ADS-B waves with all 4 corner-post entry points (`NW`, `SW`, `NE`, `SE`) active simultaneously.
Multi-runway parallel configs use the KDFW-specific FAA simultaneous independent parallel final separation rule (`independent_parallel_sep_nm = 0.71` NM ≈ 4,300 ft once both aircraft are established on distinct parallel finals; standard 3 NM / 1,000 ft everywhere else including turn-on; per-runway FAF wake time spacing and per-runway CPS).
Incomplete/infeasible waves and off-chart interventions are reported separately from fuel, delay, and `J_ops` metrics (plan §3.2).

## 1. Completion, Structure & Validation Summary

| Rung | Report | Wall (s) | P1 Feas (MM Mono) | Branches (Sing / Unass) | Cross Viols (Raw -> Dec) | In-Sample Complete | Held-Out Complete (Dec vs Hand, Off-chart) |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| Rung 1: KDFW 18R (1 runway, all 4 entries NW/SW/NE/SE) | [exp01_18r_4entry.md](exp01_18r_4entry.md) | 404.6 | 14/14 (True) | 10 (3 / 1) | 8 -> **4** | 8/14 | **8/16** (off=0) vs Hand 15/16 |
| Rung 2: KDFW South Dual Parallels (18R + 17C, all 4 entries) | [exp02_south_dual.md](exp02_south_dual.md) | 701.1 | 14/14 (True) | 18 (6 / 8) | 50 -> **21** | 10/14 | **10/16** (off=0) vs Hand 15/16 |

## 2. Held-Out Operational Quality (Completed Waves Only, Deconflicted Extracted vs Hand Baseline)

| Rung | Extracted Complete | Fuel/Flight (kg) | Mean Delay (s) | Mean `J_ops` | Crossings/Wave | Hand Complete | Hand Mean `J_ops` |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `18r_4entry` | 8/16 | 142.9 | 59.7 | 1545.3 | 3.8 | 15/16 | 2846.5 |
| `south_dual` | 10/16 | 160.5 | 118.6 | 2923.0 | 5.4 | 15/16 | 3710.0 |
