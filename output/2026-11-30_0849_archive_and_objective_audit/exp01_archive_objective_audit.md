# Experiment 1: Archive Exact-Objective Pass, Mixed Chart Replay, and Objective-Geometry Audit

## 1. Exact-objective coordinate pass regression benchmark

- Priced arm objective: **52729.41664** (mean J_ops=1809.14, penalty_excess=2621.21)
- Zero-price arm objective: **52706.88416** (mean J_ops=1706.57, penalty_excess=2701.24)
- Global best of all 64 combinations: **52649.36212** (bits=101001, n_priced=3)
- `exact_objective_pass` from priced incumbent: **52649.36212** (3 updates: burst_01_KDFW_18R_w038_burst, nominal_00_KDFW_18R_w020_burst, nominal_01_KDFW_18R_w016_nominal)
- Matches global 64-combo optimum: **True**

## 2. Mixed-portfolio chart extraction and replay

- Extracted branches: **8** (NW_B0(sup=15), NW_B1(sup=4), NW_B2(sup=3), NW_B3(sup=1), SW_B0(sup=7), SW_B1(sup=1), SW_B2(sup=1), SW_B3(sup=1))
- Unassigned source flights: **3**
- Chart-only complete waves: **3/6**, off-chart interventions: **0**

| Wave | Complete | Off-chart | Failure |
| :--- | :---: | :---: | :--- |
| burst_00_KDFW_18R_w023_burst | False | 0 | beam emptied at step 5/6: ab9d9e-1762977093: placing it leaves a later flight without a legal slot; no compatible assignment among the verified chart levers; missing 6 flights |
| burst_01_KDFW_18R_w038_burst | False | 0 | a71337-1762989432: entry is 7.7 NM from the nearest charted IF (entry_capture_nm=6.0); missing 6 flights |
| burst_02_KDFW_18R_w014_burst | False | 0 | beam emptied at step 5/6: a178de-1762966009: placing it leaves a later flight without a legal slot; no compatible assignment among the verified chart levers; missing 6 flights |
| nominal_00_KDFW_18R_w020_burst | True | 0 |  |
| nominal_01_KDFW_18R_w016_nominal | True | 0 |  |
| nominal_02_KDFW_18R_w000_nominal | True | 0 |  |

### Validation findings on mixed chart

- NW: 2 flight(s) unassigned (exceeded 4 branches/stream)
- SW: 1 flight(s) unassigned (exceeded 4 branches/stream)
- NW_B0: fit below thresholds after retries (max_dev=0.47 NM, edge_support=0.60, turn_support=0.47)
- NW_B3: fit below thresholds after retries (max_dev=0.38 NM, edge_support=0.78, turn_support=0.25)
- SW_B1: fit below thresholds after retries (max_dev=1.01 NM, edge_support=0.69, turn_support=0.39)
- SW_B3: fit below thresholds after retries (max_dev=1.13 NM, edge_support=0.64, turn_support=0.31)
- crossing_altitude: NW_B0: NW_B0 x NW_B2 cross at (-22.7, -29.9) NM with 20 ft separation < 1000 ft (NW_B2 at 11510 ft, NW_B0 at 11530 ft)
- crossing_altitude: NW_B1: NW_B1 x NW_B2 cross at (-24.5, -15.7) NM with 444 ft separation < 1000 ft (NW_B2 at 11505 ft, NW_B1 at 11061 ft)
- crossing_altitude: NW_B1: NW_B1 x SW_B1 cross at (-14.4, -1.8) NM with 434 ft separation < 1000 ft (SW_B1 at 6763 ft, NW_B1 at 6329 ft)
- crossing_altitude: SW_B0: SW_B0 x SW_B2 cross at (23.5, -25.4) NM with 245 ft separation < 1000 ft (SW_B2 at 14419 ft, SW_B0 at 14174 ft)
- crossing_altitude: SW_B0: SW_B0 x SW_B3 cross at (26.5, -27.2) NM with 0 ft separation < 1000 ft (SW_B3 at 14999 ft, SW_B0 at 14999 ft)
- crossing_altitude: SW_B2: SW_B2 x SW_B3 cross at (21.3, -27.2) NM with 140 ft separation < 1000 ft (SW_B3 at 14150 ft, SW_B2 at 14010 ft)
- crossing_altitude: SW_B2: SW_B2 x SW_B3 cross at (10.0, -27.3) NM with 806 ft separation < 1000 ft (SW_B3 at 12288 ft, SW_B2 at 11482 ft)

## 3. Objective vs. geometry across all 64 feasible portfolios

Positive correlation means **lower objective -> lower metric** (aligned when lower metric is better).

| Metric | Zero arm | Priced arm | Best mixed (52,649.36) | Pearson r (vs obj) | Spearman rho (vs obj) |
| :--- | ---: | ---: | ---: | ---: | ---: |
| mean_j_ops | 1706.575 | 1809.136 | 1753.391 | +0.308 | +0.357 |
| penalty_excess | 2701.241 | 2621.212 | 2596.903 | +0.808 | +0.815 |
| occupied_cells | 439.000 | 394.000 | 400.000 | +0.583 | +0.526 |
| effective_cells | 247.095 | 224.237 | 221.789 | +0.749 | +0.742 |
| distance_NW_nm | 5.090 | 5.270 | 5.158 | +0.291 | +0.274 |
| distance_SW_nm | 4.732 | 5.067 | 4.149 | +0.646 | +0.656 |
| distance_pooled_nm | 5.034 | 5.239 | 5.002 | +0.715 | +0.711 |
| fuel_mean_kg | 138.659 | 143.764 | 139.555 | +0.555 | +0.537 |
| delay_mean_s | 62.088 | 66.839 | 64.470 | +0.153 | +0.189 |
