# Experiment 0: Baseline (6 waves, explore=10, w_cross=40)

## Configuration & Phase 1 Summary

- Training waves: **6** (3 nominal, 3 burst)
- Phase 1 config: `explore_iters=10`, `mm_iters=12`, `lam_final=12.0`, `w_cross=40.0`, `n_candidates=56`, `beam_width=2`
- Wall time: **391.9 s**
- MM status: `full_bank`, monotone: **True**

### Phase 1 Incomplete / Infeasible & Off-Chart (reported separately)

- Feasible training waves: **6/6**
- Excluded / infeasible waves: **0**
- Phase 1 off-chart interventions: **0**

## Raw Merge-Tree Chart

- Branches: **7** (singletons: **1**, unassigned source flights: **1**, altitude-constrained waypoints: **0**)
- Validation findings: **4** `crossing_altitude`, **2** other

### Completion & Off-Chart Interventions (reported separately)

- In-sample chart-only completion: **3/6** (incomplete: **3**, off-chart: **0**)
- Disjoint 20-wave held-out completion: **19/20** (**10/10** nominal, **9/10** burst; incomplete: **1**, off-chart: **0**)

### Fuel, Delay & In-Wave Crossings (completed waves only)

- In-sample (completed): mean fuel **903.3 kg**, mean delay **540.4 s**, mean `J_ops` **2007.2**, total in-wave crossings **22**
- Held-out 20 (completed): mean fuel **735.2 kg**, mean delay **281.7 s**, mean `J_ops` **1606.1**, total in-wave crossings **213**

### Extracted Branches

- `NW_B0` (sup=18, edge=0.74, turn=0.73): NW_B00(-21.7,-31.2) -> NW_M1(-16.5,-20.4) -> TAN(-7.9,-2.4) -> JOIN(-4.0,0.0) -> FAF(0.0,0.0)
- `NW_B1` (sup=2, edge=0.87, turn=0.75): NW_B10(-29.0,-24.6) -> NW_M1(-16.5,-20.4) -> TAN(-7.9,-2.4) -> JOIN(-4.0,0.0) -> FAF(0.0,0.0)
- `NW_B2` (sup=2, edge=0.71, turn=0.6): NW_B20(-21.7,-31.2) -> NW_B21(-23.9,-2.1) -> NW_B22(-21.5,-0.7) -> TAN(-7.0,-0.1) -> JOIN(-4.0,0.0) -> FAF(0.0,0.0)
- `SW_B0` (sup=9, edge=0.78, turn=0.61): SW_B00(26.5,-27.2) -> SW_M0(17.9,-22.1) -> TAN(-6.2,-8.0) -> JOIN(-4.0,0.0) -> FAF(0.0,0.0)
- `SW_B1` (sup=2, edge=0.59, turn=0.28): SW_B10(30.7,-22.4) -> SW_B11(-0.0,-20.7) -> TAN(-15.4,-7.5) -> JOIN(-12.7,0.0) -> FAF(0.0,0.0)
- `SW_B0F` (sup=5, edge=0.73, turn=0.53): SW_B0F0(30.7,-22.4) -> SW_M0(17.9,-22.1) -> TAN(-6.2,-8.0) -> JOIN(-4.0,0.0) -> FAF(0.0,0.0)
- `NW_B5` (sup=1, edge=0.79, turn=0.55): NW_B50(-29.0,-24.6) -> NW_B51(-20.1,-2.0) -> TAN(-9.1,-0.4) -> JOIN(-4.0,0.0) -> FAF(0.0,0.0)

### Validation Findings

- NW: 1 flight(s) unassigned (exceeded 4 branches/stream)
- SW_B1: fit below thresholds after retries (max_dev=0.89 NM, edge_support=0.59, turn_support=0.28)
- crossing_altitude: NW_B1: NW_B1 x NW_B2 cross at (-22.4, -22.4) NM with 153 ft separation < 1000 ft (NW_B2 at 11356 ft, NW_B1 at 11509 ft)
- crossing_altitude: NW_B2: NW_B2 x SW_B1 cross at (-14.4, -0.4) NM with 65 ft separation < 1000 ft (SW_B1 at 6626 ft, NW_B2 at 6690 ft)
- crossing_altitude: NW_B2: NW_B2 x NW_B5 cross at (-23.3, -10.2) NM with 415 ft separation < 1000 ft (NW_B5 at 10268 ft, NW_B2 at 9852 ft)
- crossing_altitude: SW_B1: SW_B1 x NW_B5 cross at (-15.8, -1.4) NM with 285 ft separation < 1000 ft (NW_B5 at 6731 ft, SW_B1 at 7016 ft)

### Held-Out 20-Wave Replay Breakdown

| Wave | Kind | Complete | Off-chart | Fuel (kg) | Delay (s) | Crossings | Failure |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :--- |
| KDFW_18R_w001_nominal | nominal | True | 0 | 634.3 | 139.3 | 10 |  |
| KDFW_18R_w002_nominal | nominal | True | 0 | 678.5 | 319.7 | 10 |  |
| KDFW_18R_w003_nominal | nominal | True | 0 | 752.9 | 347.5 | 15 |  |
| KDFW_18R_w004_nominal | nominal | True | 0 | 799.1 | 278.0 | 15 |  |
| KDFW_18R_w005_nominal | nominal | True | 0 | 744.5 | 84.1 | 15 |  |
| KDFW_18R_w006_nominal | nominal | True | 0 | 756.4 | 95.2 | 15 |  |
| KDFW_18R_w008_nominal | nominal | True | 0 | 708.2 | 215.4 | 8 |  |
| KDFW_18R_w009_nominal | nominal | True | 0 | 656.5 | 82.1 | 10 |  |
| KDFW_18R_w010_nominal | nominal | True | 0 | 578.7 | 224.1 | 10 |  |
| KDFW_18R_w011_nominal | nominal | True | 0 | 593.4 | 160.3 | 10 |  |
| KDFW_18R_w007_burst | burst | True | 0 | 815.2 | 524.5 | 11 |  |
| KDFW_18R_w041_burst | burst | True | 0 | 824.7 | 355.6 | 10 |  |
| KDFW_18R_w043_burst | burst | True | 0 | 848.9 | 249.4 | 10 |  |
| KDFW_18R_w044_burst | burst | True | 0 | 778.0 | 411.7 | 10 |  |
| KDFW_18R_w051_burst | burst | True | 0 | 678.7 | 254.1 | 15 |  |
| KDFW_18R_w053_burst | burst | True | 0 | 658.5 | 314.2 | 15 |  |
| KDFW_18R_w061_burst | burst | True | 0 | 830.7 | 335.7 | 7 |  |
| KDFW_18R_w062_burst | burst | True | 0 | 722.7 | 362.0 | 10 |  |
| KDFW_18R_w063_burst | burst | False | 0 | - | - | - | a1f4cd-1763580321: entry is 6.6 NM from the nearest charted IF (entry_capture_nm=6.0); missing 6 flights |
| KDFW_18R_w069_burst | burst | True | 0 | 908.6 | 598.7 | 7 |  |

## Phase 2 Altitude-Window Deconflicted Chart

- Branches: **7** (singletons: **1**, unassigned source flights: **1**, altitude-constrained waypoints: **4**)
- Validation findings: **0** `crossing_altitude`, **2** other

### Completion & Off-Chart Interventions (reported separately)

- In-sample chart-only completion: **4/6** (incomplete: **2**, off-chart: **0**)
- Disjoint 20-wave held-out completion: **19/20** (**10/10** nominal, **9/10** burst; incomplete: **1**, off-chart: **0**)

### Fuel, Delay & In-Wave Crossings (completed waves only)

- In-sample (completed): mean fuel **775.3 kg**, mean delay **358.4 s**, mean `J_ops` **1692.8**, total in-wave crossings **38**
- Held-out 20 (completed): mean fuel **734.4 kg**, mean delay **276.4 s**, mean `J_ops` **1609.9**, total in-wave crossings **219**

### Extracted Branches

- `NW_B0` (sup=18, edge=0.74, turn=0.73): NW_B00(-21.7,-31.2) -> NW_M1(-16.5,-20.4) -> TAN(-7.9,-2.4) -> JOIN(-4.0,0.0) -> FAF(0.0,0.0)
- `NW_B1` (sup=2, edge=0.87, turn=0.75): NW_B10(-29.0,-24.6) -> NW_M1(-16.5,-20.4) -> TAN(-7.9,-2.4) -> JOIN(-4.0,0.0) -> FAF(0.0,0.0)
- `NW_B2` (sup=2, edge=0.71, turn=0.6): NW_B20(-21.7,-31.2) -> NW_B2X1(-22.4,-22.4,<=10300) -> NW_B2X2(-23.3,-10.2,<=9100) -> NW_B21(-23.9,-2.1) -> NW_B22(-21.5,-0.7) -> NW_B2X0(-14.4,-0.4,>=7800) -> TAN(-7.0,-0.1) -> JOIN(-4.0,0.0) -> FAF(0.0,0.0)
- `SW_B0` (sup=9, edge=0.78, turn=0.61): SW_B00(26.5,-27.2) -> SW_M0(17.9,-22.1) -> TAN(-6.2,-8.0) -> JOIN(-4.0,0.0) -> FAF(0.0,0.0)
- `SW_B1` (sup=2, edge=0.59, turn=0.28): SW_B10(30.7,-22.4) -> SW_B11(-0.0,-20.7) -> TAN(-15.4,-7.5) -> JOIN(-12.7,0.0) -> FAF(0.0,0.0)
- `SW_B0F` (sup=5, edge=0.73, turn=0.53): SW_B0F0(30.7,-22.4) -> SW_M0(17.9,-22.1) -> TAN(-6.2,-8.0) -> JOIN(-4.0,0.0) -> FAF(0.0,0.0)
- `NW_B5` (sup=1, edge=0.79, turn=0.55): NW_B50(-29.0,-24.6) -> NW_B51(-20.1,-2.0) -> NW_B5X0(-15.8,-1.4,<=5800) -> TAN(-9.1,-0.4) -> JOIN(-4.0,0.0) -> FAF(0.0,0.0)

### Validation Findings

- NW: 1 flight(s) unassigned (exceeded 4 branches/stream)
- SW_B1: fit below thresholds after retries (max_dev=0.89 NM, edge_support=0.59, turn_support=0.28)

### Held-Out 20-Wave Replay Breakdown

| Wave | Kind | Complete | Off-chart | Fuel (kg) | Delay (s) | Crossings | Failure |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :--- |
| KDFW_18R_w001_nominal | nominal | True | 0 | 634.3 | 139.3 | 10 |  |
| KDFW_18R_w002_nominal | nominal | True | 0 | 678.5 | 319.7 | 10 |  |
| KDFW_18R_w003_nominal | nominal | True | 0 | 752.9 | 347.5 | 15 |  |
| KDFW_18R_w004_nominal | nominal | True | 0 | 799.1 | 278.0 | 15 |  |
| KDFW_18R_w005_nominal | nominal | True | 0 | 744.5 | 84.1 | 15 |  |
| KDFW_18R_w006_nominal | nominal | True | 0 | 756.4 | 95.2 | 15 |  |
| KDFW_18R_w008_nominal | nominal | True | 0 | 708.2 | 215.4 | 8 |  |
| KDFW_18R_w009_nominal | nominal | True | 0 | 656.5 | 82.1 | 10 |  |
| KDFW_18R_w010_nominal | nominal | True | 0 | 578.7 | 224.1 | 10 |  |
| KDFW_18R_w011_nominal | nominal | True | 0 | 593.4 | 160.3 | 10 |  |
| KDFW_18R_w007_burst | burst | True | 0 | 844.2 | 523.6 | 8 |  |
| KDFW_18R_w041_burst | burst | True | 0 | 841.1 | 280.7 | 10 |  |
| KDFW_18R_w043_burst | burst | True | 0 | 861.9 | 231.2 | 10 |  |
| KDFW_18R_w044_burst | burst | True | 0 | 817.0 | 460.6 | 10 |  |
| KDFW_18R_w051_burst | burst | True | 0 | 678.7 | 254.1 | 15 |  |
| KDFW_18R_w053_burst | burst | True | 0 | 658.5 | 314.2 | 15 |  |
| KDFW_18R_w061_burst | burst | True | 0 | 662.0 | 262.3 | 15 |  |
| KDFW_18R_w062_burst | burst | True | 0 | 769.2 | 355.2 | 11 |  |
| KDFW_18R_w063_burst | burst | False | 0 | - | - | - | a1f4cd-1763580321: entry is 6.6 NM from the nearest charted IF (entry_capture_nm=6.0); missing 6 flights |
| KDFW_18R_w069_burst | burst | True | 0 | 917.7 | 623.0 | 7 |  |

