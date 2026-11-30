# Matched route-shaping measurements

## Completion and interventions

### Run

- Phase 1 completed 6/6 waves. Excluded waves: none.
- Phase 1 off-chart interventions 0.

## Route movement and MM

- 24/36 flights moved at least 0.25 NM on average from their first accepted exploration route (64 corresponding horizontal stations).
- Mean explore_B relative occupancy change 0.1157.
- MM accepted [3, 1, 3, 1, 0] wave updates. Objective 52862.9128 to 52826.5957. Monotone True.

## Chart support

- NW support [14, 4, 3, 1], out of 25 stream flights. Top share 56.0%.
- SW support [5, 1, 1, 1], out of 11 stream flights. Top share 45.5%.

## Paired operational and upstream metrics

Waves scored together: burst_00_KDFW_18R_w023_burst, burst_01_KDFW_18R_w038_burst, burst_02_KDFW_18R_w014_burst, nominal_00_KDFW_18R_w020_burst, nominal_01_KDFW_18R_w016_nominal, nominal_02_KDFW_18R_w000_nominal.

Upstream excludes the mandatory final box through 4.5 NM. Top-fifth share uses occupied cells. Lateral distance averages all same-stream flight pairs at 64 normalized upstream arc-length stations. ADS-B transit spans the observed boundary to the runway. Simulation spans projected entry to the FAF.

| Metric | Iteration 0 | Final MM |
|---|---:|---:|
| waves | 6.0000 | 6.0000 |
| flights | 36.0000 | 36.0000 |
| fuel_total_kg | 5525.7596 | 5211.7902 |
| fuel_mean_kg | 153.4933 | 144.7719 |
| delay_mean_s | 71.8393 | 64.9825 |
| delay_p90_s | 230.7600 | 183.2574 |
| delay_max_s | 293.5776 | 354.4527 |
| occupied_cells | 480.0000 | 446.0000 |
| effective_cells | 163.5801 | 140.3755 |
| top_20pct_share | 0.5742 | 0.6172 |
| distance_SW_nm | 4.9926 | 5.9147 |
| distance_NW_nm | 6.1980 | 5.1536 |
| distance_pooled_nm | 6.0113 | 5.2715 |
| adsb_matches | 36.0000 | 36.0000 |
| adsb_transit_mean_s | 975.4167 | 975.4167 |
| ref_transit_mean_s | 575.4679 | 575.4679 |
| flown_transit_mean_s | 647.3072 | 640.4504 |
