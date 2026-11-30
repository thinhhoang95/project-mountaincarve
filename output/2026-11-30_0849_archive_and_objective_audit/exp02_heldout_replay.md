# Experiment 2: Frozen Chart Generalization on Held-Out Unseen Waves

- Training cohort: 6 waves (6/6 in-sample chart-only complete).
- Held-out unseen cohort: **11 waves** (6 nominal, 5 burst), zero overlap with training waves, fixed `entry_capture_nm=6.0`, no branch changes.
- Frozen extracted chart: **8 branches**, 7 validation findings.
- Hand-designed baseline chart: **4 branches**, 2 validation findings.

## Completion and off-chart interventions (reported separately)

| Chart | Held-out total | Nominal | Burst | Off-chart interventions |
| :--- | :---: | :---: | :---: | :---: |
| Frozen extracted (8 br) | **8/11** | 5/6 | 3/5 | 0 |
| Hand-designed (4 br) | **1/11** | 1/6 | 0/5 | 0 |

## Per-wave held-out replay (frozen extracted chart)

| Wave | Kind | Flights | Complete | Off-chart | Failure reason |
| :--- | :---: | :---: | :---: | :---: | :--- |
| KDFW_18R_w001_nominal | nominal | 5 | True | 0 |  |
| KDFW_18R_w002_nominal | nominal | 6 | True | 0 |  |
| KDFW_18R_w003_nominal | nominal | 6 | True | 0 |  |
| KDFW_18R_w004_nominal | nominal | 6 | False | 0 | ac5d38-1762952404: no valid on-chart lever (10 simulated, 0 reached the gate); missing 6 flights |
| KDFW_18R_w005_nominal | nominal | 6 | True | 0 |  |
| KDFW_18R_w006_nominal | nominal | 6 | True | 0 |  |
| KDFW_18R_w007_burst | burst | 6 | True | 0 |  |
| KDFW_18R_w015_burst | burst | 6 | True | 0 |  |
| KDFW_18R_w021_burst | burst | 6 | True | 0 |  |
| KDFW_18R_w022_burst | burst | 6 | False | 0 | beam emptied at step 5/6: abe65a-1762976173: placing it leaves a later flight without a legal slot; no compatible assignment among the verified chart levers; missing 6 flights |
| KDFW_18R_w039_burst | burst | 6 | False | 0 | ad5480-1762989869: no valid on-chart lever (10 simulated, 0 reached the gate); missing 6 flights |

## Paired fuel and delay on waves feasible for both charts (1/11 waves)

| Metric | Frozen extracted | Hand-designed |
| :--- | ---: | ---: |
| mean_j_ops | 2194.44 | 2700.31 |
| fuel_mean_kg | 153.49 | 176.38 |
| delay_mean_s | 74.84 | 115.78 |
| delay_p90_s | 118.62 | 175.08 |
