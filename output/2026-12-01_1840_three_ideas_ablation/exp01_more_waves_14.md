# Experiment 1 (Idea 1): More Training Waves (14 waves: 7 nominal + 7 burst)

## Configuration & Phase 1 Summary

- Training waves: **14** (7 nominal, 7 burst)
- Phase 1 config: `explore_iters=10`, `mm_iters=8`, `lam_final=12.0`, `w_cross=40.0`, `n_candidates=56`, `beam_width=2`
- Wall time: **806.1 s**
- MM status: `full_bank`, monotone: **True**

### Phase 1 Incomplete / Infeasible & Off-Chart (reported separately)

- Feasible training waves: **14/14**
- Excluded / infeasible waves: **0**
- Phase 1 off-chart interventions: **0**

## Raw Merge-Tree Chart

- Branches: **8** (singletons: **2**, unassigned source flights: **2**, altitude-constrained waypoints: **0**)
- Validation findings: **7** `crossing_altitude`, **2** other

### Completion & Off-Chart Interventions (reported separately)

- In-sample chart-only completion: **12/14** (incomplete: **2**, off-chart: **0**)
- Disjoint 20-wave held-out completion: **20/20** (**10/10** nominal, **10/10** burst; incomplete: **0**, off-chart: **0**)

### Fuel, Delay & In-Wave Crossings (completed waves only)

- In-sample (completed): mean fuel **882.6 kg**, mean delay **652.9 s**, mean `J_ops` **2112.0**, total in-wave crossings **75**
- Held-out 20 (completed): mean fuel **721.4 kg**, mean delay **273.9 s**, mean `J_ops` **1396.3**, total in-wave crossings **132**

### Extracted Branches

- `NW_B0` (sup=31, edge=0.92, turn=0.88): NW_B00(-22.7,-30.5) -> NW_M2(-12.2,-10.2) -> NW_M3(-10.8,-7.6) -> TAN(-8.1,-2.3) -> JOIN(-4.3,0.0) -> FAF(0.0,0.0)
- `NW_B1` (sup=10, edge=1.0, turn=1.0): NW_B10(-29.0,-24.6) -> NW_M2(-12.2,-10.2) -> TAN(-8.1,-2.3) -> JOIN(-4.3,0.0) -> FAF(0.0,0.0)
- `NW_B2` (sup=2, edge=0.76, turn=0.47): NW_B20(-21.7,-31.2) -> NW_B21(-14.9,-10.4) -> NW_B22(-16.5,-7.8) -> TAN(-20.2,-8.5) -> RFJ1(-25.3,-4.7) -> JOIN(-21.0,0.0) -> FAF(0.0,0.0)
- `SW_B0` (sup=28, edge=0.88, turn=0.74): SW_B00(28.9,-24.7) -> TAN(-5.8,-8.1) -> RFJ1(-8.2,-3.3) -> JOIN(-4.0,0.0) -> FAF(0.0,0.0)
- `SW_B1` (sup=2, edge=0.81, turn=0.55): SW_B10(30.6,-22.5) -> TAN(-14.0,-8.4) -> RFJ1(-16.9,-3.6) -> JOIN(-12.7,0.0) -> FAF(0.0,0.0)
- `SW_B2` (sup=2, edge=0.85, turn=0.63): SW_B20(30.8,-22.3) -> TAN(-18.7,-8.4) -> RFJ1(-21.8,-3.7) -> JOIN(-17.6,0.0) -> FAF(0.0,0.0)
- `NW_B8` (sup=1, edge=0.76, turn=0.53): NW_B80(-33.0,-18.8) -> NW_M3(-10.8,-7.6) -> TAN(-8.1,-2.3) -> JOIN(-4.3,0.0) -> FAF(0.0,0.0)
- `SW_B4` (sup=1, edge=0.77, turn=0.61): SW_B40(26.5,-27.2) -> SW_B41(15.5,-19.1) -> TAN(-9.6,-8.2) -> RFJ1(-12.0,-3.4) -> JOIN(-7.8,0.0) -> FAF(0.0,0.0)

### Validation Findings

- NW: 2 flight(s) unassigned (exceeded 4 branches/stream)
- NW_B2: fit below thresholds after retries (max_dev=2.07 NM, edge_support=0.76, turn_support=0.47)
- crossing_altitude: NW_B0: NW_B0 x SW_B4 cross at (-10.7, -7.4) NM with 801 ft separation < 1000 ft (SW_B4 at 6935 ft, NW_B0 at 6134 ft)
- crossing_altitude: NW_B1: NW_B1 x SW_B4 cross at (-10.7, -7.4) NM with 801 ft separation < 1000 ft (SW_B4 at 6935 ft, NW_B1 at 6134 ft)
- crossing_altitude: NW_B2: NW_B2 x SW_B2 cross at (-19.1, -8.3) NM with 874 ft separation < 1000 ft (SW_B2 at 10103 ft, NW_B2 at 10977 ft)
- crossing_altitude: SW_B1: SW_B1 x SW_B2 cross at (23.9, -20.4) NM with 243 ft separation < 1000 ft (SW_B2 at 14345 ft, SW_B1 at 14102 ft)
- crossing_altitude: SW_B1: SW_B1 x SW_B4 cross at (3.5, -13.9) NM with 610 ft separation < 1000 ft (SW_B4 at 10709 ft, SW_B1 at 11318 ft)
- crossing_altitude: SW_B2: SW_B2 x SW_B4 cross at (8.3, -16.0) NM with 842 ft separation < 1000 ft (SW_B4 at 11973 ft, SW_B2 at 12815 ft)
- crossing_altitude: NW_B8: NW_B8 x SW_B4 cross at (-10.7, -7.4) NM with 801 ft separation < 1000 ft (SW_B4 at 6935 ft, NW_B8 at 6134 ft)

### Held-Out 20-Wave Replay Breakdown

| Wave | Kind | Complete | Off-chart | Fuel (kg) | Delay (s) | Crossings | Failure |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :--- |
| KDFW_18R_w001_nominal | nominal | True | 0 | 619.0 | 243.5 | 4 |  |
| KDFW_18R_w002_nominal | nominal | True | 0 | 657.5 | 281.6 | 7 |  |
| KDFW_18R_w003_nominal | nominal | True | 0 | 796.9 | 160.8 | 7 |  |
| KDFW_18R_w004_nominal | nominal | True | 0 | 777.4 | 253.3 | 6 |  |
| KDFW_18R_w005_nominal | nominal | True | 0 | 721.3 | 49.2 | 6 |  |
| KDFW_18R_w006_nominal | nominal | True | 0 | 711.4 | 76.6 | 6 |  |
| KDFW_18R_w008_nominal | nominal | True | 0 | 618.2 | 142.7 | 10 |  |
| KDFW_18R_w009_nominal | nominal | True | 0 | 628.9 | 40.8 | 4 |  |
| KDFW_18R_w010_nominal | nominal | True | 0 | 551.1 | 175.3 | 4 |  |
| KDFW_18R_w011_nominal | nominal | True | 0 | 594.8 | 40.9 | 6 |  |
| KDFW_18R_w007_burst | burst | True | 0 | 773.5 | 531.0 | 6 |  |
| KDFW_18R_w041_burst | burst | True | 0 | 758.5 | 325.3 | 7 |  |
| KDFW_18R_w043_burst | burst | True | 0 | 724.4 | 300.9 | 7 |  |
| KDFW_18R_w044_burst | burst | True | 0 | 957.5 | 666.5 | 6 |  |
| KDFW_18R_w051_burst | burst | True | 0 | 811.4 | 353.7 | 6 |  |
| KDFW_18R_w053_burst | burst | True | 0 | 639.6 | 325.9 | 7 |  |
| KDFW_18R_w061_burst | burst | True | 0 | 665.3 | 195.4 | 15 |  |
| KDFW_18R_w062_burst | burst | True | 0 | 708.2 | 325.9 | 8 |  |
| KDFW_18R_w063_burst | burst | True | 0 | 742.5 | 212.5 | 6 |  |
| KDFW_18R_w069_burst | burst | True | 0 | 971.4 | 776.6 | 4 |  |

## Phase 2 Altitude-Window Deconflicted Chart

- Branches: **8** (singletons: **2**, unassigned source flights: **2**, altitude-constrained waypoints: **5**)
- Validation findings: **0** `crossing_altitude`, **2** other

### Completion & Off-Chart Interventions (reported separately)

- In-sample chart-only completion: **13/14** (incomplete: **1**, off-chart: **0**)
- Disjoint 20-wave held-out completion: **20/20** (**10/10** nominal, **10/10** burst; incomplete: **0**, off-chart: **0**)

### Fuel, Delay & In-Wave Crossings (completed waves only)

- In-sample (completed): mean fuel **930.8 kg**, mean delay **712.8 s**, mean `J_ops` **2267.8**, total in-wave crossings **87**
- Held-out 20 (completed): mean fuel **771.5 kg**, mean delay **354.8 s**, mean `J_ops` **1563.7**, total in-wave crossings **130**

### Extracted Branches

- `NW_B0` (sup=31, edge=0.92, turn=0.88): NW_B00(-22.7,-30.5) -> NW_M2(-12.2,-10.2) -> NW_M3(-10.8,-7.6) -> TAN(-8.1,-2.3) -> JOIN(-4.3,0.0) -> FAF(0.0,0.0)
- `NW_B1` (sup=10, edge=1.0, turn=1.0): NW_B10(-29.0,-24.6) -> NW_M2(-12.2,-10.2) -> TAN(-8.1,-2.3) -> JOIN(-4.3,0.0) -> FAF(0.0,0.0)
- `NW_B2` (sup=2, edge=0.76, turn=0.47): NW_B20(-21.7,-31.2) -> NW_B21(-14.9,-10.4) -> NW_B22(-16.5,-7.8) -> TAN(-20.2,-8.5) -> RFJ1(-25.3,-4.7) -> JOIN(-21.0,0.0) -> FAF(0.0,0.0)
- `SW_B0` (sup=28, edge=0.88, turn=0.74): SW_B00(28.9,-24.7) -> SW_B0X0(11.6,-16.5,<=10500) -> TAN(-5.8,-8.1) -> RFJ1(-8.2,-3.3) -> JOIN(-4.0,0.0) -> FAF(0.0,0.0)
- `SW_B1` (sup=2, edge=0.81, turn=0.55): SW_B10(30.6,-22.5) -> SW_B1X0(23.9,-20.4,<=13100) -> TAN(-14.0,-8.4) -> RFJ1(-16.9,-3.6) -> JOIN(-12.7,0.0) -> FAF(0.0,0.0)
- `SW_B2` (sup=2, edge=0.85, turn=0.63): SW_B20(30.8,-22.3) -> TAN(-18.7,-8.4,<=9800) -> RFJ1(-21.8,-3.7) -> JOIN(-17.6,0.0) -> FAF(0.0,0.0)
- `NW_B8` (sup=1, edge=0.76, turn=0.53): NW_B80(-33.0,-18.8) -> NW_M3(-10.8,-7.6) -> TAN(-8.1,-2.3) -> JOIN(-4.3,0.0) -> FAF(0.0,0.0)
- `SW_B4` (sup=1, edge=0.77, turn=0.61): SW_B40(26.5,-27.2) -> SW_B41(15.5,-19.1) -> SW_B4X0(3.5,-13.9,<=9700) -> TAN(-9.6,-8.2,>=7800) -> RFJ1(-12.0,-3.4) -> JOIN(-7.8,0.0) -> FAF(0.0,0.0)

### Validation Findings

- NW: 2 flight(s) unassigned (exceeded 4 branches/stream)
- NW_B2: fit below thresholds after retries (max_dev=2.07 NM, edge_support=0.76, turn_support=0.47)

### Held-Out 20-Wave Replay Breakdown

| Wave | Kind | Complete | Off-chart | Fuel (kg) | Delay (s) | Crossings | Failure |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :--- |
| KDFW_18R_w001_nominal | nominal | True | 0 | 718.2 | 188.0 | 3 |  |
| KDFW_18R_w002_nominal | nominal | True | 0 | 670.9 | 300.2 | 7 |  |
| KDFW_18R_w003_nominal | nominal | True | 0 | 845.4 | 242.7 | 7 |  |
| KDFW_18R_w004_nominal | nominal | True | 0 | 834.9 | 371.4 | 6 |  |
| KDFW_18R_w005_nominal | nominal | True | 0 | 736.8 | 126.4 | 6 |  |
| KDFW_18R_w006_nominal | nominal | True | 0 | 741.9 | 132.7 | 6 |  |
| KDFW_18R_w008_nominal | nominal | True | 0 | 683.7 | 232.4 | 12 |  |
| KDFW_18R_w009_nominal | nominal | True | 0 | 639.4 | 90.9 | 4 |  |
| KDFW_18R_w010_nominal | nominal | True | 0 | 658.2 | 269.3 | 3 |  |
| KDFW_18R_w011_nominal | nominal | True | 0 | 638.1 | 142.1 | 6 |  |
| KDFW_18R_w007_burst | burst | True | 0 | 800.0 | 585.6 | 4 |  |
| KDFW_18R_w041_burst | burst | True | 0 | 988.9 | 466.2 | 4 |  |
| KDFW_18R_w043_burst | burst | True | 0 | 777.0 | 418.1 | 7 |  |
| KDFW_18R_w044_burst | burst | True | 0 | 818.8 | 691.9 | 4 |  |
| KDFW_18R_w051_burst | burst | True | 0 | 766.3 | 342.4 | 9 |  |
| KDFW_18R_w053_burst | burst | True | 0 | 758.3 | 426.6 | 7 |  |
| KDFW_18R_w061_burst | burst | True | 0 | 665.3 | 195.4 | 15 |  |
| KDFW_18R_w062_burst | burst | True | 0 | 700.1 | 404.5 | 7 |  |
| KDFW_18R_w063_burst | burst | True | 0 | 764.3 | 359.6 | 6 |  |
| KDFW_18R_w069_burst | burst | True | 0 | 1223.7 | 1109.4 | 7 |  |

