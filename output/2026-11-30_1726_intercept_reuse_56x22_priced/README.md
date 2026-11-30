# Monitored Phase 1 batch (2026-11-30_1726)

| Experiment | Report | Summary |
| :--- | :--- | :--- |
| Phase 1 monitored | [exp01_phase1_monitored.md](exp01_phase1_monitored.md) | 6 waves, MM full_bank, monotone=True, converged at iter 21 (**52,344.5**), 6 branches (4 NW + 2 SW) |
| Matched $\lambda=0$ vs $\lambda=12$ ablation | [exp02_paired_ablation.md](exp02_paired_ablation.md) | Paired against `2026-11-30_1714_intercept_reuse_56x22/zero`: occupied cells **-36.4%** (431→274), effective cells **-31.8%** (150.2→102.4), pooled track distance **-36.0%** (5.41→3.46 NM), fuel **-4.7%** (140.5→133.9 kg) |
| Intercept-and-reuse & held-out replay | [exp03_reuse_and_heldout.md](exp03_reuse_and_heldout.md) | 4/36 flights use `Fix` directly; frozen 6-branch chart completes **10/11** unseen waves (**6/6 nominal, 4/5 burst**, 0 off-chart) vs 3/6 in-sample |

Dashboard data: `monitor/phase1/` (manifest, events.jsonl, snapshots).
