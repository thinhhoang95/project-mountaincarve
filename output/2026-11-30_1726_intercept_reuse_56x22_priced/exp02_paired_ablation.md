# Matched route-shaping measurements

## Completion and interventions

### Zero price

- Phase 1 completed 6/6 waves. Excluded waves: none.
- Phase 1 off-chart interventions 0.
- Chart-only replay completed 3/6. Off-chart interventions 0. Incomplete waves: burst_00_KDFW_18R_w023_burst, burst_01_KDFW_18R_w038_burst, burst_02_KDFW_18R_w014_burst.

## Route movement and MM

- 25/36 flights moved at least 0.25 NM on average from their first accepted exploration route (64 corresponding horizontal stations).
- Mean explore_B relative occupancy change 0.1388.
- MM accepted [6, 4, 2, 4, 3, 4, 1, 3, 2, 2, 4, 3] wave updates. Objective 1732.4513 to 1671.0170. Monotone True.

## Chart support

- NW support [15, 4, 3, 1], out of 25 stream flights. Top share 60.0%.
- SW support [6, 3, 1], out of 11 stream flights. Top share 54.5%.

### Trail price

- Phase 1 completed 6/6 waves. Excluded waves: none.
- Phase 1 off-chart interventions 0.
- Chart-only replay completed 3/6. Off-chart interventions 0. Incomplete waves: burst_00_KDFW_18R_w023_burst, burst_02_KDFW_18R_w014_burst, nominal_00_KDFW_18R_w020_burst.

## Route movement and MM

- 25/36 flights moved at least 0.25 NM on average from their first accepted exploration route (64 corresponding horizontal stations).
- Mean explore_B relative occupancy change 0.1307.
- MM accepted [3, 2, 5, 4, 2, 1, 2, 1, 2, 2, 2, 0] wave updates. Objective 52489.0799 to 52344.5388. Monotone True.

## Chart support

- NW support [18, 2, 1, 1], out of 25 stream flights. Top share 72.0%.
- SW support [9, 2], out of 11 stream flights. Top share 81.8%.

## Paired operational and upstream metrics

Waves scored together: burst_00_KDFW_18R_w023_burst, burst_01_KDFW_18R_w038_burst, burst_02_KDFW_18R_w014_burst, nominal_00_KDFW_18R_w020_burst, nominal_01_KDFW_18R_w016_nominal, nominal_02_KDFW_18R_w000_nominal.

Upstream excludes the mandatory final box through 4.5 NM. Top-fifth share uses occupied cells. Lateral distance averages all same-stream flight pairs at 64 normalized upstream arc-length stations. ADS-B transit spans the observed boundary to the runway. Simulation spans projected entry to the FAF.

| Metric | Zero price | Trail price |
|---|---:|---:|
| waves | 6.0000 | 6.0000 |
| flights | 36.0000 | 36.0000 |
| fuel_total_kg | 5056.2971 | 4820.8959 |
| fuel_mean_kg | 140.4527 | 133.9138 |
| delay_mean_s | 61.4779 | 68.3523 |
| delay_p90_s | 211.2349 | 249.5283 |
| delay_max_s | 254.0414 | 281.0805 |
| occupied_cells | 431.0000 | 274.0000 |
| effective_cells | 150.1580 | 102.3818 |
| top_20pct_share | 0.5924 | 0.6038 |
| distance_SW_nm | 4.2978 | 3.3989 |
| distance_NW_nm | 5.6111 | 3.4727 |
| distance_pooled_nm | 5.4077 | 3.4613 |
| adsb_matches | 36.0000 | 36.0000 |
| adsb_transit_mean_s | 975.4167 | 975.4167 |
| ref_transit_mean_s | 575.4679 | 575.4679 |
| flown_transit_mean_s | 636.9458 | 643.8202 |
