# Experiment batches

One timestamped folder per batch (`YYYY-MM-DD_HHMM_<name>/`), each with its own `README.md`
catalog.

| Batch | Contents |
| :--- | :--- |
| [2026-11-29_1053_kdfw_seasonal_demand](2026-11-29_1053_kdfw_seasonal_demand/README.md) | 12 seasonal 24 h KDFW arrival-demand sets (one mid-month Wednesday per month, Nov 2025 to Oct 2026) from OpenSky ADS-B |
| [2026-11-29_1240_phase1_monitor_smoke](2026-11-29_1240_phase1_monitor_smoke/README.md) | Smoke run of the monitoring dashboard: monitored Phase 1 (4 explore + MM) and Phase 2 extraction on 4 KDFW 18R waves |
| [2026-11-29_1741_direct_intercept_default](2026-11-29_1741_direct_intercept_default/README.md) | Monitored smoke run after making the default route fly straight to the intercept point (no built-in downwind/base); compare with 1240 |
| [2026-11-29_1137_kdfw_18r_m0_m1](2026-11-29_1137_kdfw_18r_m0_m1/README.md) | First KDFW 18R M0/M1 batch, before the 2026-11-29 review fixes (different wave bank; not comparable with the later ones) |
| [2026-11-29_1307_kdfw_18r_m0_m1](2026-11-29_1307_kdfw_18r_m0_m1/README.md) | M0/M1 after the review fixes (curated days, 6-wave bank). Hand chart `NW_EXT` branch unflyable here (2/6); superseded by 1554 |
| [2026-11-29_1541_kdfw_18r_m0_m1](2026-11-29_1541_kdfw_18r_m0_m1/README.md) | Same as 1554 except the hand chart was not yet run through the geometry validator (its report says 0 crossing-altitude violations; the true count is 2). Superseded by 1554 |
| [2026-11-29_1554_kdfw_18r_m0_m1](2026-11-29_1554_kdfw_18r_m0_m1/README.md) | **Current** M0/M1 batch: free sequencer, Phase 1 (lam_final 0 and 12), extracted/polished chart, fixed hand-designed chart (3/6 chart-only), robustness, extraction and hand-chart diagnostics |
| [2026-11-29_1612_kdfw_18r_m0_m1_cap12](2026-11-29_1612_kdfw_18r_m0_m1_cap12/README.md) | Sensitivity run of 1554 with `--entry-capture-nm 12` (all charts): extracted, polished and hand-designed chart each 5/6 chart-only; all-policy paired set grows to 4 waves |
| [2026-11-29_1837_obj1_flyable_base](2026-11-29_1837_obj1_flyable_base/README.md) | Objective 1: flyable straight-plus-tangent-RF base and reference verification across 40 waves (129/130 NW, 102/102 SW pass) |
| [2026-11-29_1842_obj1_flyable_base_verified](2026-11-29_1842_obj1_flyable_base_verified/README.md) | Objective 1: verified 3D occupied-cell Jaccard (0.932 / 0.938) on the two calibration waves |
| [2026-11-29_1845_obj2_burst_coverage](2026-11-29_1845_obj2_burst_coverage/README.md) | Objective 2: smoke-wave burst coverage verification (4/4 complete) |
| [2026-11-29_1845_obj2_stress](2026-11-29_1845_obj2_stress/README.md) | Objective 2: stress-wave feasibility run (8/8 complete, including all 4 stress bursts) |
| [2026-11-29_1850_obj3_emergence](2026-11-29_1850_obj3_emergence/README.md) | Objective 3: initial six-wave emergence run after fixing exploration acceptance |
| [2026-11-29_1853_obj3_delayed_price_paths](2026-11-29_1853_obj3_delayed_price_paths/README.md) | Objective 3: six-wave delayed price-grid paths emergence run (25/36 moved, 11 MM updates, -12.4% effective cells) |
| [2026-11-29_2334_chart_diagnostics](2026-11-29_2334_chart_diagnostics/README.md) | Objective 4: frozen-bank Phase 2 chart extraction diagnostics culminating in 6/6 chart-only replay (8 branches, 0 off-chart) |
| [2026-11-29_2334_obj4_chart_replay](2026-11-29_2334_obj4_chart_replay/README.md) | Objective 4: chart replay verification snapshot |
| [2026-11-29_2348_lambda_ablation](2026-11-29_2348_lambda_ablation/README.md) | Objective 5: matched $\lambda=0$ vs $\lambda=12$ ablation (6 waves, 6 explore + 6 MM, extracted charts: 3/6 vs 6/6 chart-only replay; 439 vs 394 occupied cells) |
| [2026-11-30_0841_fixed_objective_audit](2026-11-30_0841_fixed_objective_audit/exp01_cross_score.md) | Cross-scoring all 64 combinations of zero-price and priced wave plans under the fixed $\lambda=12$ objective (52,729.42 priced, 52,706.88 zero, 52,649.36 best mixed) |
| [2026-11-30_0849_archive_and_objective_audit](2026-11-30_0849_archive_and_objective_audit/README.md) | **Current**: `exact_objective_pass` regression benchmark (hits 52,649.36), objective-vs-geometry correlation audit across 64 portfolios, mixed chart replay (3/6), and frozen-chart held-out replay on 11 unseen waves (**8/11** vs **1/11** hand-designed) |
| [2026-11-30_0851_exact_archive_p1](2026-11-30_0851_exact_archive_p1/README.md) | End-to-end Phase 1 + extraction with per-wave archive and `exact_objective_pass` (converges at iter 10 to 52,788.9; 6/6 chart-only replay, 3 crossing findings) |
| [2026-11-30_1714_intercept_reuse_56x22](2026-11-30_1714_intercept_reuse_56x22/zero/README.md) | Zero-price ($\lambda=0$) matched arm for 56-candidate, 10-explore + 12-MM run with intercept-and-reuse and structural-only motifs (mean `J_ops` 1,671.0; 7 branches; 3/6 chart-only) |
| [2026-11-30_1726_intercept_reuse_56x22_priced](2026-11-30_1726_intercept_reuse_56x22_priced/README.md) | Priced ($\lambda=12$) 56-cand 10+12 run with intercept-and-reuse + structural-only motifs: converged to **52,344.5**, **-31.8% effective cells**, **-36.4% occupied cells**, **-36.0% track distance**, **-4.7% fuel**, **6 branches** (SW collapsed to 2), **10/11** unseen held-out waves (6/6 nom, 4/5 burst) |
| [2026-11-30_1825_vertical_band_ablation](2026-11-30_1825_vertical_band_ablation/README.md) | Matched vertical-band ablation (9-band 3D vs Binary Low/High 1–10k/10–25k ft vs Pure 2D 1–25k ft): Binary improves in-sample (5/6), cuts crossing findings in half (3 vs 6), and yields 0 SW singletons `[7, 2, 2]`, while 9-band 3D still leads on concentration (195 2D / 274 3D cells), fuel (133.9 kg), and unseen waves (**10/11** vs 8/11 Binary vs 6/11 Pure 2D) |
| [2026-11-30_2236_merge_tree_extraction](2026-11-30_2236_merge_tree_extraction/README.md) | **Current**: Merge-tree Phase 2 extraction (medoid-consensus centerline + Y-feeder splitting + shared-trunk snapping) on the `1726` priced bank: `SW_B0` & `SW_B0F` merge at `SW_M0(17.9,-22.1)` onto the dense orange trunk, `NW_B1` merges onto `NW_B0` at `NW_M1(-16.5,-20.4)`, fit warnings 3→1, crossings 6→4, **9/11** unseen waves (6/6 nom, 3/5 burst) |
