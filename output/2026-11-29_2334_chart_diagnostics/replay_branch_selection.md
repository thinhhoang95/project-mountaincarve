# Chart replay on the fixed Phase 1 cohort

## Source support and fit

- NW_B0, support 15, edge 0.600, turn 0.474. Nodes NW_B00 TAN JOIN FAF
- NW_B1, support 4, edge 0.815, turn 0.600. Nodes NW_B10 NW_B11IN NW_B11 TAN JOIN FAF
- SW_B0, support 7, edge 0.811, turn 0.696. Nodes SW_B00 TAN JOIN FAF
- SW_B1, support 1, edge 0.566, turn 0.316. Nodes SW_B10 TAN RFJ1 JOIN FAF
- SW_B2, support 1, edge 0.733, turn 0.609. Nodes SW_B20 SW_B21 SW_B22 SW_B23 TAN JOIN FAF
- NW_B4, support 1, edge 0.846, turn 0.688. Nodes NW_B40 NW_B41IN NW_B41 TAN JOIN FAF
- NW_B5, support 1, edge 0.684, turn 0.500. Nodes NW_B50 NW_B51 TAN JOIN FAF
- SW_B4, support 1, edge 0.705, turn 0.517. Nodes SW_B40 SW_B41 SW_B42 SW_B43 TAN JOIN FAF

## Geometry and transition findings

NW_B0: fit below thresholds after retries (max_dev=0.47 NM, edge_support=0.60, turn_support=0.47)
SW_B1: fit below thresholds after retries (max_dev=1.02 NM, edge_support=0.57, turn_support=0.32)
crossing_altitude: NW_B1: NW_B1 x NW_B5 cross at (-16.5, -5.0) NM with 295 ft separation < 1000 ft (NW_B5 at 7469 ft, NW_B1 at 7175 ft)
crossing_altitude: SW_B0: SW_B0 x SW_B2 cross at (21.4, -24.2) NM with 425 ft separation < 1000 ft (SW_B2 at 14020 ft, SW_B0 at 13595 ft)
crossing_altitude: SW_B1: SW_B1 x NW_B4 cross at (-20.7, -6.8) NM with 969 ft separation < 1000 ft (NW_B4 at 8513 ft, SW_B1 at 9482 ft)
crossing_altitude: SW_B2: SW_B2 x SW_B4 cross at (5.0, -28.3) NM with 346 ft separation < 1000 ft (SW_B4 at 11818 ft, SW_B2 at 11473 ft)
crossing_altitude: NW_B4: NW_B4 x NW_B5 cross at (-16.6, -4.5) NM with 186 ft separation < 1000 ft (NW_B5 at 7341 ft, NW_B4 at 7155 ft)

## Chart-only completion and interventions

- burst_00_KDFW_18R_w023_burst, complete True, off-chart 0. 
- burst_01_KDFW_18R_w038_burst, complete True, off-chart 0. 
- burst_02_KDFW_18R_w014_burst, complete True, off-chart 0. 
- nominal_00_KDFW_18R_w020_burst, complete True, off-chart 0. 
- nominal_01_KDFW_18R_w016_nominal, complete True, off-chart 0. 
- nominal_02_KDFW_18R_w000_nominal, complete True, off-chart 0. 
