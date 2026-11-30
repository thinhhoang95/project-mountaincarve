# Chart replay on the fixed Phase 1 cohort

## Source support and fit

- NW_B0, support 15, edge 0.600, turn 0.474. Nodes NW_B00 TAN JOIN FAF
- NW_B1, support 4, edge 0.815, turn 0.600. Nodes NW_B10 NW_B11IN NW_B11 TAN JOIN FAF
- NW_B2, support 3, edge 0.844, turn 0.667. Nodes NW_B20 NW_B21IN NW_B21 TAN JOIN FAF
- NW_B3, support 1, edge 0.778, turn 0.250. Nodes NW_B30 NW_B31 NW_B32 NW_B33 NW_B34 TAN JOIN FAF
- SW_B0, support 7, edge 0.811, turn 0.696. Nodes SW_B00 TAN JOIN FAF
- SW_B1, support 1, edge 0.566, turn 0.316. Nodes SW_B10 TAN RFJ1 JOIN FAF
- SW_B2, support 1, edge 0.733, turn 0.609. Nodes SW_B20 SW_B21 SW_B22 SW_B23 TAN JOIN FAF
- SW_B3, support 1, edge 0.694, turn 0.375. Nodes SW_B30 SW_B31IN SW_B31 TAN JOIN FAF

## Geometry and transition findings

NW: 2 cluster(s) / 2 flight(s) unassigned (more than 4 clusters)
NW_B0: fit below thresholds after retries (max_dev=0.47 NM, edge_support=0.60, turn_support=0.47)
NW_B3: fit below thresholds after retries (max_dev=0.38 NM, edge_support=0.78, turn_support=0.25)
SW: 1 cluster(s) / 1 flight(s) unassigned (more than 4 clusters)
SW_B1: fit below thresholds after retries (max_dev=1.02 NM, edge_support=0.57, turn_support=0.32)
SW_B3: fit below thresholds after retries (max_dev=1.13 NM, edge_support=0.69, turn_support=0.38)
crossing_altitude: NW_B0: NW_B0 x NW_B2 cross at (-22.7, -29.9) NM with 20 ft separation < 1000 ft (NW_B2 at 11510 ft, NW_B0 at 11530 ft)
crossing_altitude: NW_B1: NW_B1 x NW_B3 cross at (-28.9, -24.0) NM with 333 ft separation < 1000 ft (NW_B3 at 13772 ft, NW_B1 at 13440 ft)
crossing_altitude: NW_B1: NW_B1 x NW_B3 cross at (-28.2, -20.3) NM with 960 ft separation < 1000 ft (NW_B3 at 13611 ft, NW_B1 at 12651 ft)
crossing_altitude: NW_B2: NW_B2 x SW_B1 cross at (-21.3, -2.8) NM with 65 ft separation < 1000 ft (SW_B1 at 8512 ft, NW_B2 at 8447 ft)
crossing_altitude: SW_B0: SW_B0 x SW_B2 cross at (21.4, -24.2) NM with 425 ft separation < 1000 ft (SW_B2 at 14020 ft, SW_B0 at 13595 ft)
crossing_altitude: SW_B0: SW_B0 x SW_B3 cross at (26.5, -27.2) NM with 0 ft separation < 1000 ft (SW_B3 at 14999 ft, SW_B0 at 14999 ft)
crossing_altitude: SW_B2: SW_B2 x SW_B3 cross at (10.7, -27.3) NM with 43 ft separation < 1000 ft (SW_B3 at 12407 ft, SW_B2 at 12364 ft)
crossing_altitude: SW_B2: SW_B2 x SW_B3 cross at (2.6, -26.3) NM with 190 ft separation < 1000 ft (SW_B3 at 11020 ft, SW_B2 at 10830 ft)

## Chart-only completion and interventions

- burst_00_KDFW_18R_w023_burst, complete True, off-chart 0. 
- burst_01_KDFW_18R_w038_burst, complete False, off-chart 0. a71337-1762989432: entry is 7.7 NM from the nearest charted IF (entry_capture_nm=6.0); missing 6 flights
- burst_02_KDFW_18R_w014_burst, complete False, off-chart 0. beam emptied at step 5/6: a178de-1762966009: placing it leaves a later flight without a legal slot; no compatible assignment among the verified chart levers; missing 6 flights
- nominal_00_KDFW_18R_w020_burst, complete True, off-chart 0. 
- nominal_01_KDFW_18R_w016_nominal, complete True, off-chart 0. 
- nominal_02_KDFW_18R_w000_nominal, complete True, off-chart 0. 
