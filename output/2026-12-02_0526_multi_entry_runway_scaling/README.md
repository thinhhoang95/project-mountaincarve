# Multi-Entry & Multi-Runway Gradual Scaling Batch (2026-12-02_0526)

Gradual scaling on real KDFW ADS-B waves with all 4 corner-post entry points (`NW`, `SW`, `NE`, `SE`) active simultaneously.
Multi-runway parallel configs use the KDFW-specific FAA simultaneous independent parallel final separation rule (`independent_parallel_sep_nm = 0.71` NM ≈ 4,300 ft once both aircraft are established on distinct parallel finals; standard 3 NM / 1,000 ft everywhere else including turn-on; per-runway FAF wake time spacing and per-runway CPS).
Incomplete/infeasible waves and off-chart interventions are reported separately from fuel, delay, and `J_ops` metrics (plan §3.2).

## 1. Completion, Structure & Validation Summary

| Rung | Report | Wall (s) | P1 Feas (MM Mono) | Branches (Sing / Unass) | Cross Viols (Raw -> Dec) | In-Sample Complete | Held-Out Complete (Dec vs Hand, Off-chart) |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| Rung 1: KDFW 18R (1 runway, all 4 entries NW/SW/NE/SE) | [exp01_18r_4entry.md](exp01_18r_4entry.md) | 260.2 | 9/10 (True) | 11 (3 / 1) | 6 -> **0** | 6/10 | **3/12** (off=0) vs Hand 3/12 |
| Rung 2: KDFW South Dual Parallels (18R + 17C, all 4 entries) | [exp02_south_dual.md](exp02_south_dual.md) | 602.0 | 10/10 (True) | 15 (8 / 0) | 28 -> **13** | 10/10 | **4/12** (off=0) vs Hand 0/12 |

## 2. Held-Out Operational Quality (Completed Waves Only, Deconflicted Extracted vs Hand Baseline)

| Rung | Extracted Complete | Fuel/Flight (kg) | Mean Delay (s) | Mean `J_ops` | Crossings/Wave | Hand Complete | Hand Mean `J_ops` |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `18r_4entry` | 3/12 | 123.5 | 43.1 | 1368.8 | 6.0 | 3/12 | 3312.4 |
| `south_dual` | 4/12 | 147.1 | 108.9 | 2743.4 | 6.5 | 0/12 | n/a |
