# Experiment 3a (Idea 3a): Higher Phase 1 Crossing Penalty (w_cross=150)

## Configuration & Phase 1 Summary

- Training waves: **6** (3 nominal, 3 burst)
- Phase 1 config: `explore_iters=10`, `mm_iters=8`, `lam_final=12.0`, `w_cross=150.0`, `n_candidates=56`, `beam_width=2`
- Wall time: **895.9 s**
- MM status: `full_bank`, monotone: **True**

### Phase 1 Incomplete / Infeasible & Off-Chart (reported separately)

- Feasible training waves: **6/6**
- Excluded / infeasible waves: **0**
- Phase 1 off-chart interventions: **0**

## Raw Merge-Tree Chart

- Branches: **8** (singletons: **1**, unassigned source flights: **1**, altitude-constrained waypoints: **0**)
- Validation findings: **4** `crossing_altitude`, **2** other

### Completion & Off-Chart Interventions (reported separately)

- In-sample chart-only completion: **3/6** (incomplete: **3**, off-chart: **0**)
- Disjoint 20-wave held-out completion: **17/20** (**9/10** nominal, **8/10** burst; incomplete: **3**, off-chart: **0**)

### Fuel, Delay & In-Wave Crossings (completed waves only)

- In-sample (completed): mean fuel **847.0 kg**, mean delay **540.1 s**, mean `J_ops` **2003.8**, total in-wave crossings **26**
- Held-out 20 (completed): mean fuel **744.6 kg**, mean delay **287.7 s**, mean `J_ops` **1533.7**, total in-wave crossings **152**

### Extracted Branches

- `NW_B0` (sup=15, edge=0.85, turn=0.81): NW_B00(-21.7,-31.2) -> TAN(-7.9,-2.4) -> JOIN(-4.0,0.0) -> FAF(0.0,0.0)
- `NW_B1` (sup=4, edge=0.89, turn=0.7): NW_B10(-21.7,-31.2) -> NW_B11(-19.7,-29.3) -> NW_B12(-11.3,-28.6) -> NW_B13(-9.2,-26.0) -> NW_B14(-9.9,-22.8) -> NW_B15(-18.4,-15.3) -> NW_M0(-17.8,-12.5) -> TAN(-15.7,-3.3) -> JOIN(-11.6,0.0) -> FAF(0.0,0.0)
- `NW_B2` (sup=3, edge=0.96, turn=0.88): NW_B20(-29.0,-24.6) -> NW_M0(-17.8,-12.5) -> TAN(-15.7,-3.3) -> JOIN(-11.6,0.0) -> FAF(0.0,0.0)
- `NW_B3` (sup=2, edge=0.97, turn=0.71): NW_B30(-29.0,-24.6) -> NW_B31(-27.9,-22.3) -> NW_B32(-26.5,-0.5) -> NW_B33(-25.2,2.0) -> NW_B34(-22.6,2.8) -> TAN(-6.8,0.2) -> JOIN(-4.0,0.0) -> FAF(0.0,0.0)
- `SW_B0` (sup=8, edge=0.82, turn=0.76): SW_B00(26.6,-27.2) -> SW_M0(14.5,-20.1) -> TAN(-6.2,-8.0) -> JOIN(-4.0,0.0) -> FAF(0.0,0.0)
- `SW_B1` (sup=2, edge=0.73, turn=0.43): SW_B10(30.7,-22.4) -> TAN(-19.3,-8.4) -> RFJ1(-22.4,-3.7) -> JOIN(-18.1,0.0) -> FAF(0.0,0.0)
- `SW_B2` (sup=1, edge=0.69, turn=0.5): SW_B20(30.6,-22.5) -> TAN(-9.3,-8.3) -> RFJ1(-12.1,-3.6) -> JOIN(-7.8,0.0) -> FAF(0.0,0.0)
- `SW_B0F` (sup=4, edge=0.71, turn=0.62): SW_B0F0(30.6,-22.6) -> SW_M0(14.5,-20.1) -> TAN(-6.2,-8.0) -> JOIN(-4.0,0.0) -> FAF(0.0,0.0)

### Validation Findings

- NW: 1 flight(s) unassigned (exceeded 4 branches/stream)
- SW_B1: fit below thresholds after retries (max_dev=1.02 NM, edge_support=0.73, turn_support=0.43)
- crossing_altitude: NW_B0: NW_B0 x NW_B1 cross at (-21.7, -31.1) NM with 160 ft separation < 1000 ft (NW_B1 at 12443 ft, NW_B0 at 12283 ft)
- crossing_altitude: NW_B0: NW_B0 x SW_B2 cross at (-10.4, -7.7) NM with 907 ft separation < 1000 ft (SW_B2 at 6921 ft, NW_B0 at 6013 ft)
- crossing_altitude: SW_B0: SW_B0 x SW_B2 cross at (0.1, -11.7) NM with 763 ft separation < 1000 ft (SW_B2 at 8526 ft, SW_B0 at 7763 ft)
- crossing_altitude: SW_B2: SW_B2 x SW_B0F cross at (0.1, -11.7) NM with 763 ft separation < 1000 ft (SW_B0F at 7763 ft, SW_B2 at 8526 ft)

### Held-Out 20-Wave Replay Breakdown

| Wave | Kind | Complete | Off-chart | Fuel (kg) | Delay (s) | Crossings | Failure |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :--- |
| KDFW_18R_w001_nominal | nominal | True | 0 | 630.1 | 132.7 | 10 |  |
| KDFW_18R_w002_nominal | nominal | False | 0 | - | - | - | a99b5f-1762951100: no valid on-chart lever (35 simulated, 0 reached the gate); missing 6 flights |
| KDFW_18R_w003_nominal | nominal | True | 0 | 745.6 | 283.2 | 10 |  |
| KDFW_18R_w004_nominal | nominal | True | 0 | 851.4 | 465.4 | 9 |  |
| KDFW_18R_w005_nominal | nominal | True | 0 | 734.4 | 66.6 | 15 |  |
| KDFW_18R_w006_nominal | nominal | True | 0 | 754.2 | 112.7 | 10 |  |
| KDFW_18R_w008_nominal | nominal | True | 0 | 728.1 | 293.7 | 7 |  |
| KDFW_18R_w009_nominal | nominal | True | 0 | 659.2 | 85.2 | 6 |  |
| KDFW_18R_w010_nominal | nominal | True | 0 | 633.7 | 246.7 | 4 |  |
| KDFW_18R_w011_nominal | nominal | True | 0 | 601.4 | 158.6 | 6 |  |
| KDFW_18R_w007_burst | burst | True | 0 | 850.9 | 530.1 | 5 |  |
| KDFW_18R_w041_burst | burst | True | 0 | 863.4 | 293.1 | 9 |  |
| KDFW_18R_w043_burst | burst | True | 0 | 855.6 | 320.5 | 9 |  |
| KDFW_18R_w044_burst | burst | True | 0 | 733.5 | 416.7 | 8 |  |
| KDFW_18R_w051_burst | burst | True | 0 | 677.7 | 248.7 | 15 |  |
| KDFW_18R_w053_burst | burst | True | 0 | 724.7 | 327.8 | 9 |  |
| KDFW_18R_w061_burst | burst | True | 0 | 686.8 | 239.0 | 11 |  |
| KDFW_18R_w062_burst | burst | False | 0 | - | - | - | a32056-1763579631: no valid on-chart lever (35 simulated, 0 reached the gate); missing 6 flights |
| KDFW_18R_w063_burst | burst | False | 0 | - | - | - | a1f4cd-1763580321: entry is 6.6 NM from the nearest charted IF (entry_capture_nm=6.0); missing 6 flights |
| KDFW_18R_w069_burst | burst | True | 0 | 926.8 | 669.5 | 9 |  |

## Phase 2 Altitude-Window Deconflicted Chart

- Branches: **8** (singletons: **1**, unassigned source flights: **1**, altitude-constrained waypoints: **2**)
- Validation findings: **1** `crossing_altitude`, **2** other

### Completion & Off-Chart Interventions (reported separately)

- In-sample chart-only completion: **3/6** (incomplete: **3**, off-chart: **0**)
- Disjoint 20-wave held-out completion: **17/20** (**9/10** nominal, **8/10** burst; incomplete: **3**, off-chart: **0**)

### Fuel, Delay & In-Wave Crossings (completed waves only)

- In-sample (completed): mean fuel **847.0 kg**, mean delay **540.1 s**, mean `J_ops` **2003.8**, total in-wave crossings **26**
- Held-out 20 (completed): mean fuel **744.5 kg**, mean delay **287.8 s**, mean `J_ops` **1533.8**, total in-wave crossings **152**

### Extracted Branches

- `NW_B0` (sup=15, edge=0.85, turn=0.81): NW_B00(-21.7,-31.2) -> TAN(-7.9,-2.4) -> JOIN(-4.0,0.0) -> FAF(0.0,0.0)
- `NW_B1` (sup=4, edge=0.89, turn=0.7): NW_B10(-21.7,-31.2) -> NW_B11(-19.7,-29.3) -> NW_B12(-11.3,-28.6) -> NW_B13(-9.2,-26.0) -> NW_B14(-9.9,-22.8) -> NW_B15(-18.4,-15.3) -> NW_M0(-17.8,-12.5) -> TAN(-15.7,-3.3) -> JOIN(-11.6,0.0) -> FAF(0.0,0.0)
- `NW_B2` (sup=3, edge=0.96, turn=0.88): NW_B20(-29.0,-24.6) -> NW_M0(-17.8,-12.5) -> TAN(-15.7,-3.3) -> JOIN(-11.6,0.0) -> FAF(0.0,0.0)
- `NW_B3` (sup=2, edge=0.97, turn=0.71): NW_B30(-29.0,-24.6) -> NW_B31(-27.9,-22.3) -> NW_B32(-26.5,-0.5) -> NW_B33(-25.2,2.0) -> NW_B34(-22.6,2.8) -> TAN(-6.8,0.2) -> JOIN(-4.0,0.0) -> FAF(0.0,0.0)
- `SW_B0` (sup=8, edge=0.82, turn=0.76): SW_B00(26.6,-27.2) -> SW_M0(14.5,-20.1) -> TAN(-6.2,-8.0) -> JOIN(-4.0,0.0) -> FAF(0.0,0.0)
- `SW_B1` (sup=2, edge=0.73, turn=0.43): SW_B10(30.7,-22.4) -> TAN(-19.3,-8.4) -> RFJ1(-22.4,-3.7) -> JOIN(-18.1,0.0) -> FAF(0.0,0.0)
- `SW_B2` (sup=1, edge=0.69, turn=0.5): SW_B20(30.6,-22.5) -> SW_B2X0(0.1,-11.7,>=9000) -> TAN(-9.3,-8.3,>=7500) -> RFJ1(-12.1,-3.6) -> JOIN(-7.8,0.0) -> FAF(0.0,0.0)
- `SW_B0F` (sup=4, edge=0.71, turn=0.62): SW_B0F0(30.6,-22.6) -> SW_M0(14.5,-20.1) -> TAN(-6.2,-8.0) -> JOIN(-4.0,0.0) -> FAF(0.0,0.0)

### Validation Findings

- NW: 1 flight(s) unassigned (exceeded 4 branches/stream)
- SW_B1: fit below thresholds after retries (max_dev=1.02 NM, edge_support=0.73, turn_support=0.43)
- crossing_altitude: NW_B0: NW_B0 x NW_B1 cross at (-21.7, -31.1) NM with 160 ft separation < 1000 ft (NW_B1 at 12443 ft, NW_B0 at 12283 ft)

### Held-Out 20-Wave Replay Breakdown

| Wave | Kind | Complete | Off-chart | Fuel (kg) | Delay (s) | Crossings | Failure |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :--- |
| KDFW_18R_w001_nominal | nominal | True | 0 | 630.1 | 132.7 | 10 |  |
| KDFW_18R_w002_nominal | nominal | False | 0 | - | - | - | a99b5f-1762951100: no valid on-chart lever (35 simulated, 0 reached the gate); missing 6 flights |
| KDFW_18R_w003_nominal | nominal | True | 0 | 745.6 | 283.2 | 10 |  |
| KDFW_18R_w004_nominal | nominal | True | 0 | 851.7 | 466.5 | 9 |  |
| KDFW_18R_w005_nominal | nominal | True | 0 | 734.4 | 66.6 | 15 |  |
| KDFW_18R_w006_nominal | nominal | True | 0 | 754.2 | 112.7 | 10 |  |
| KDFW_18R_w008_nominal | nominal | True | 0 | 728.1 | 293.7 | 7 |  |
| KDFW_18R_w009_nominal | nominal | True | 0 | 659.2 | 85.2 | 6 |  |
| KDFW_18R_w010_nominal | nominal | True | 0 | 632.9 | 247.2 | 4 |  |
| KDFW_18R_w011_nominal | nominal | True | 0 | 601.4 | 158.6 | 6 |  |
| KDFW_18R_w007_burst | burst | True | 0 | 850.9 | 530.0 | 5 |  |
| KDFW_18R_w041_burst | burst | True | 0 | 863.4 | 293.1 | 9 |  |
| KDFW_18R_w043_burst | burst | True | 0 | 854.8 | 321.0 | 9 |  |
| KDFW_18R_w044_burst | burst | True | 0 | 733.5 | 416.7 | 8 |  |
| KDFW_18R_w051_burst | burst | True | 0 | 677.7 | 248.7 | 15 |  |
| KDFW_18R_w053_burst | burst | True | 0 | 724.7 | 327.8 | 9 |  |
| KDFW_18R_w061_burst | burst | True | 0 | 686.8 | 239.0 | 11 |  |
| KDFW_18R_w062_burst | burst | False | 0 | - | - | - | a32056-1763579631: no valid on-chart lever (35 simulated, 0 reached the gate); missing 6 flights |
| KDFW_18R_w063_burst | burst | False | 0 | - | - | - | a1f4cd-1763580321: entry is 6.6 NM from the nearest charted IF (entry_capture_nm=6.0); missing 6 flights |
| KDFW_18R_w069_burst | burst | True | 0 | 926.8 | 669.5 | 9 |  |

