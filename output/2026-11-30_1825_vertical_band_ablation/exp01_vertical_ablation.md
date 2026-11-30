# Experiment 1: Vertical Band Resolution Ablation (9-band 3D vs Binary Low/High vs Pure 2D)

All three arms use the exact same 6 training waves, 11 held-out unseen waves, `lam_final=12.0`, `n_candidates=56`, `explore_iters=10`, `mm_iters=12`, `seed=0`, and identical 3D hard separation (3 NM / 1,000 ft) and keep-out constraints.

## Completion, chart simplicity, and off-chart interventions (reported separately)

| Arm | Phase 1 | Branches | NW support | SW support | Unassigned | Fit / Crossing findings | In-sample (6) | Held-out (11) | Off-chart |
| :--- | :---: | :---: | :--- | :--- | :---: | :---: | :---: | :---: | :---: |
| 9-band 3D (2k ft) | 6/6 | **6** | [18, 2, 1, 1] | [9, 2] | 1 | 3 / 6 | **3/6** | **10/11** (6/6 nom, 4/5 burst) | 0 |
| Binary 2-band (1-10k / 10-25k) | 6/6 | **7** | [17, 2, 1, 1] | [7, 2, 2] | 0 | 1 / 3 | **5/6** | **8/11** (5/6 nom, 3/5 burst) | 0 |
| Pure 2D (1-25k) | 6/6 | **7** | [17, 2, 1, 1] | [7, 1, 1] | 0 | 2 / 5 | **5/6** | **6/11** (4/6 nom, 2/5 burst) | 0 |

## Common-grid upstream concentration and operational metrics (6 training waves / 36 flights)

| Arm | 2D occ cells | 2D eff cells | 3D occ cells | 3D eff cells | Dist NW (NM) | Dist SW (NM) | Dist pooled (NM) | Fuel (kg) | Delay mean / p90 (s) |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | :---: |
| 9-band 3D (2k ft) | 195 | 119.0 | 274 | 151.4 | 3.47 | 3.40 | 3.46 | 133.91 | 68.4 / 249.5 |
| Binary 2-band (1-10k / 10-25k) | 230 | 139.7 | 327 | 181.4 | 4.34 | 3.33 | 4.19 | 135.69 | 63.4 / 244.0 |
| Pure 2D (1-25k) | 201 | 128.4 | 329 | 181.5 | 4.16 | 3.50 | 4.05 | 136.50 | 64.8 / 246.6 |
