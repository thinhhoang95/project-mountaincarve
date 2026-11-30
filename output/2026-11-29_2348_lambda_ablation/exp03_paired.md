# Matched route-shaping measurements

## Completion and interventions

### Zero price

- Phase 1 completed 6/6 waves. Excluded waves: none.
- Phase 1 off-chart interventions 0.
- Chart-only replay completed 3/6. Off-chart interventions 0. Incomplete waves: burst_00_KDFW_18R_w023_burst, burst_01_KDFW_18R_w038_burst, burst_02_KDFW_18R_w014_burst.

## Route movement and MM

- 26/36 flights moved at least 0.25 NM on average from their first accepted exploration route (64 corresponding horizontal stations).
- Mean explore_B relative occupancy change 0.1578.
- MM accepted [4, 3, 3, 3, 5, 2] wave updates. Objective 1752.5467 to 1706.5745. Monotone True.

## Chart support

- NW support [15, 4, 3, 1], out of 25 stream flights. Top share 60.0%.
- SW support [7, 2, 1, 1], out of 11 stream flights. Top share 63.6%.

### Trail price

- Phase 1 completed 6/6 waves. Excluded waves: none.
- Phase 1 off-chart interventions 0.
- Chart-only replay completed 6/6. Off-chart interventions 0. Incomplete waves: none.

## Route movement and MM

- 25/36 flights moved at least 0.25 NM on average from their first accepted exploration route (64 corresponding horizontal stations).
- Mean explore_B relative occupancy change 0.1053.
- MM accepted [2, 2, 2, 2, 2, 1] wave updates. Objective 52846.1690 to 52729.4166. Monotone True.

## Chart support

- NW support [15, 4, 1, 1], out of 25 stream flights. Top share 60.0%.
- SW support [7, 1, 1, 1], out of 11 stream flights. Top share 63.6%.

## Paired operational and upstream metrics

Waves scored together: burst_00_KDFW_18R_w023_burst, burst_01_KDFW_18R_w038_burst, burst_02_KDFW_18R_w014_burst, nominal_00_KDFW_18R_w020_burst, nominal_01_KDFW_18R_w016_nominal, nominal_02_KDFW_18R_w000_nominal.

Upstream excludes the mandatory final box through 4.5 NM. Top-fifth share uses occupied cells. Lateral distance averages all same-stream flight pairs at 64 normalized upstream arc-length stations. ADS-B transit spans the observed boundary to the runway. Simulation spans projected entry to the FAF.

| Metric | Zero price | Trail price |
|---|---:|---:|
| waves | 6.0000 | 6.0000 |
| flights | 36.0000 | 36.0000 |
| fuel_total_kg | 4991.7158 | 5175.4988 |
| fuel_mean_kg | 138.6588 | 143.7639 |
| delay_mean_s | 62.0876 | 66.8392 |
| delay_p90_s | 198.2531 | 182.6819 |
| delay_max_s | 312.3617 | 326.4021 |
| occupied_cells | 439.0000 | 394.0000 |
| effective_cells | 148.2554 | 143.2776 |
| top_20pct_share | 0.5892 | 0.5883 |
| distance_SW_nm | 4.7277 | 5.0580 |
| distance_NW_nm | 5.0799 | 5.2613 |
| distance_pooled_nm | 5.0253 | 5.2298 |
| adsb_matches | 36.0000 | 36.0000 |
| adsb_transit_mean_s | 975.4167 | 975.4167 |
| ref_transit_mean_s | 575.4679 | 575.4679 |
| flown_transit_mean_s | 637.5555 | 642.3071 |
