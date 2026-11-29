# Experiment batches

One timestamped folder per batch (`YYYY-MM-DD_HHMM_<name>/`), each with its own `README.md`
catalog.

| Batch | Contents |
| :--- | :--- |
| [2026-11-29_1053_kdfw_seasonal_demand](2026-11-29_1053_kdfw_seasonal_demand/README.md) | 12 seasonal 24 h KDFW arrival-demand sets (one mid-month Wednesday per month, Nov 2025 to Oct 2026) from OpenSky ADS-B |
| [2026-11-29_1240_phase1_monitor_smoke](2026-11-29_1240_phase1_monitor_smoke/README.md) | Smoke run of the monitoring dashboard: monitored Phase 1 (4 explore + MM) and Phase 2 extraction on 4 KDFW 18R waves |
| [2026-11-29_1137_kdfw_18r_m0_m1](2026-11-29_1137_kdfw_18r_m0_m1/README.md) | First KDFW 18R M0/M1 batch, before the 2026-11-29 review fixes (different wave bank; not comparable with the later ones) |
| [2026-11-29_1307_kdfw_18r_m0_m1](2026-11-29_1307_kdfw_18r_m0_m1/README.md) | M0/M1 after the review fixes (curated days, 6-wave bank). Hand chart `NW_EXT` branch unflyable here (2/6); superseded by 1554 |
| [2026-11-29_1541_kdfw_18r_m0_m1](2026-11-29_1541_kdfw_18r_m0_m1/README.md) | Same as 1554 except the hand chart was not yet run through the geometry validator (its report says 0 crossing-altitude violations; the true count is 2). Superseded by 1554 |
| [2026-11-29_1554_kdfw_18r_m0_m1](2026-11-29_1554_kdfw_18r_m0_m1/README.md) | **Current** M0/M1 batch: free sequencer, Phase 1 (lam_final 0 and 12), extracted/polished chart, fixed hand-designed chart (3/6 chart-only), robustness, extraction and hand-chart diagnostics |
| [2026-11-29_1612_kdfw_18r_m0_m1_cap12](2026-11-29_1612_kdfw_18r_m0_m1_cap12/README.md) | Sensitivity run of 1554 with `--entry-capture-nm 12` (all charts): extracted, polished and hand-designed chart each 5/6 chart-only; all-policy paired set grows to 4 waves |
