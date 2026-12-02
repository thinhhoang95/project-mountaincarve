# Experiment 2 (Idea 2): Longer Stage 1 Exploration (explore_iters=14)

## Configuration & Phase 1 Summary

- Training waves: **6** (3 nominal, 3 burst)
- Phase 1 config: `explore_iters=14`, `mm_iters=8`, `lam_final=12.0`, `w_cross=40.0`, `n_candidates=56`, `beam_width=2`
- Wall time: **326.3 s**
- MM status: `full_bank`, monotone: **True**

### Phase 1 Incomplete / Infeasible & Off-Chart (reported separately)

- Feasible training waves: **6/6**
- Excluded / infeasible waves: **0**
- Phase 1 off-chart interventions: **0**

## Raw Merge-Tree Chart

- Branches: **8** (singletons: **3**, unassigned source flights: **0**, altitude-constrained waypoints: **0**)
- Validation findings: **1** `crossing_altitude`, **2** other

### Completion & Off-Chart Interventions (reported separately)

- In-sample chart-only completion: **4/6** (incomplete: **2**, off-chart: **0**)
- Disjoint 20-wave held-out completion: **19/20** (**10/10** nominal, **9/10** burst; incomplete: **1**, off-chart: **0**)

### Fuel, Delay & In-Wave Crossings (completed waves only)

- In-sample (completed): mean fuel **960.0 kg**, mean delay **731.0 s**, mean `J_ops` **2406.5**, total in-wave crossings **35**
- Held-out 20 (completed): mean fuel **704.8 kg**, mean delay **253.3 s**, mean `J_ops` **1619.5**, total in-wave crossings **254**

### Extracted Branches

- `NW_B0` (sup=15, edge=0.76, turn=0.63): NW_B00(-22.9,-30.3) -> NW_M0(-12.0,-10.1) -> NW_M1(-10.6,-7.5) -> TAN(-7.8,-2.2) -> JOIN(-4.0,0.0) -> FAF(0.0,0.0)
- `NW_B1` (sup=4, edge=0.64, turn=0.62): NW_B10(-29.0,-24.6) -> NW_M0(-12.0,-10.1) -> TAN(-7.8,-2.2) -> JOIN(-4.0,0.0) -> FAF(0.0,0.0)
- `NW_B3` (sup=1, edge=0.64, turn=0.27): NW_B30(-29.0,-24.5) -> NW_B31(-26.1,-23.3) -> NW_B32(-12.0,-24.8) -> NW_B33(-8.9,-22.3) -> NW_B34(-9.5,-18.4) -> TAN(-21.3,-7.4) -> JOIN(-18.4,0.0) -> FAF(0.0,0.0)
- `SW_B0` (sup=7, edge=0.82, turn=0.62): SW_B00(30.7,-22.4) -> SW_M0(11.2,-14.8) -> TAN(-5.5,-8.3) -> RFJ1(-8.2,-3.5) -> JOIN(-4.0,0.0) -> FAF(0.0,0.0)
- `SW_B1` (sup=2, edge=0.78, turn=0.57): SW_B10(26.5,-27.2) -> SW_B11IN(0.5,-25.2) -> SW_B11(-3.3,-22.1) -> TAN(-8.1,-5.5) -> JOIN(-4.0,0.0) -> FAF(0.0,0.0)
- `SW_B2` (sup=1, edge=0.75, turn=0.43): SW_B20(30.7,-22.4) -> SW_B21IN(-4.1,-23.8) -> SW_B21(-7.9,-21.7) -> TAN(-16.9,-6.4) -> JOIN(-13.2,0.0) -> FAF(0.0,0.0)
- `SW_B0F` (sup=2, edge=0.66, turn=0.42): SW_B0F0(26.5,-27.2) -> SW_M0(11.2,-14.8) -> TAN(-5.5,-8.3) -> RFJ1(-8.2,-3.5) -> JOIN(-4.0,0.0) -> FAF(0.0,0.0)
- `NW_B4` (sup=1, edge=0.88, turn=0.81): NW_B40(-33.4,-18.2) -> NW_M1(-10.6,-7.5) -> TAN(-7.8,-2.2) -> JOIN(-4.0,0.0) -> FAF(0.0,0.0)

### Validation Findings

- NW_B3: fit below thresholds after retries (max_dev=1.12 NM, edge_support=0.64, turn_support=0.27)
- SW_B2: fit below thresholds after retries (max_dev=0.85 NM, edge_support=0.75, turn_support=0.43)
- crossing_altitude: NW_B1: NW_B1 x NW_B3 cross at (-28.7, -24.4) NM with 312 ft separation < 1000 ft (NW_B3 at 13773 ft, NW_B1 at 13461 ft)

### Held-Out 20-Wave Replay Breakdown

| Wave | Kind | Complete | Off-chart | Fuel (kg) | Delay (s) | Crossings | Failure |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :--- |
| KDFW_18R_w001_nominal | nominal | True | 0 | 627.0 | 128.2 | 10 |  |
| KDFW_18R_w002_nominal | nominal | True | 0 | 655.1 | 270.9 | 15 |  |
| KDFW_18R_w003_nominal | nominal | True | 0 | 730.8 | 148.1 | 15 |  |
| KDFW_18R_w004_nominal | nominal | True | 0 | 777.7 | 255.0 | 15 |  |
| KDFW_18R_w005_nominal | nominal | True | 0 | 718.5 | 42.7 | 15 |  |
| KDFW_18R_w006_nominal | nominal | True | 0 | 716.6 | 60.0 | 15 |  |
| KDFW_18R_w008_nominal | nominal | True | 0 | 693.7 | 390.0 | 15 |  |
| KDFW_18R_w009_nominal | nominal | True | 0 | 625.8 | 34.8 | 10 |  |
| KDFW_18R_w010_nominal | nominal | True | 0 | 550.2 | 170.2 | 10 |  |
| KDFW_18R_w011_nominal | nominal | True | 0 | 605.0 | 52.0 | 10 |  |
| KDFW_18R_w007_burst | burst | True | 0 | 834.9 | 552.9 | 12 |  |
| KDFW_18R_w041_burst | burst | True | 0 | 757.0 | 320.6 | 15 |  |
| KDFW_18R_w043_burst | burst | True | 0 | 723.4 | 302.9 | 15 |  |
| KDFW_18R_w044_burst | burst | True | 0 | 820.6 | 680.7 | 11 |  |
| KDFW_18R_w051_burst | burst | True | 0 | 854.2 | 359.3 | 11 |  |
| KDFW_18R_w053_burst | burst | True | 0 | 637.8 | 317.7 | 15 |  |
| KDFW_18R_w061_burst | burst | True | 0 | 656.3 | 264.2 | 15 |  |
| KDFW_18R_w062_burst | burst | True | 0 | 702.1 | 259.8 | 15 |  |
| KDFW_18R_w063_burst | burst | True | 0 | 704.4 | 203.1 | 15 |  |
| KDFW_18R_w069_burst | burst | False | 0 | - | - | - | beam emptied at step 4/6: a23138-1763586720: placing it leaves a later flight without a legal slot; no compatible assignment among the verified chart levers; missing 6 flights |

## Phase 2 Altitude-Window Deconflicted Chart

- Branches: **8** (singletons: **3**, unassigned source flights: **0**, altitude-constrained waypoints: **1**)
- Validation findings: **1** `crossing_altitude`, **2** other

### Completion & Off-Chart Interventions (reported separately)

- In-sample chart-only completion: **3/6** (incomplete: **3**, off-chart: **0**)
- Disjoint 20-wave held-out completion: **19/20** (**10/10** nominal, **9/10** burst; incomplete: **1**, off-chart: **0**)

### Fuel, Delay & In-Wave Crossings (completed waves only)

- In-sample (completed): mean fuel **1012.0 kg**, mean delay **747.8 s**, mean `J_ops` **2453.7**, total in-wave crossings **24**
- Held-out 20 (completed): mean fuel **854.5 kg**, mean delay **489.3 s**, mean `J_ops` **2036.9**, total in-wave crossings **213**

### Extracted Branches

- `NW_B0` (sup=15, edge=0.76, turn=0.63): NW_B00(-22.9,-30.3) -> NW_M0(-12.0,-10.1) -> NW_M1(-10.6,-7.5) -> TAN(-7.8,-2.2) -> JOIN(-4.0,0.0) -> FAF(0.0,0.0)
- `NW_B1` (sup=4, edge=0.64, turn=0.62): NW_B10(-29.0,-24.6) -> NW_M0(-12.0,-10.1,<=4648) -> TAN(-7.8,-2.2) -> JOIN(-4.0,0.0) -> FAF(0.0,0.0)
- `NW_B3` (sup=1, edge=0.64, turn=0.27): NW_B30(-29.0,-24.5) -> NW_B31(-26.1,-23.3) -> NW_B32(-12.0,-24.8) -> NW_B33(-8.9,-22.3) -> NW_B34(-9.5,-18.4) -> TAN(-21.3,-7.4) -> JOIN(-18.4,0.0) -> FAF(0.0,0.0)
- `SW_B0` (sup=7, edge=0.82, turn=0.62): SW_B00(30.7,-22.4) -> SW_M0(11.2,-14.8) -> TAN(-5.5,-8.3) -> RFJ1(-8.2,-3.5) -> JOIN(-4.0,0.0) -> FAF(0.0,0.0)
- `SW_B1` (sup=2, edge=0.78, turn=0.57): SW_B10(26.5,-27.2) -> SW_B11IN(0.5,-25.2) -> SW_B11(-3.3,-22.1) -> TAN(-8.1,-5.5) -> JOIN(-4.0,0.0) -> FAF(0.0,0.0)
- `SW_B2` (sup=1, edge=0.75, turn=0.43): SW_B20(30.7,-22.4) -> SW_B21IN(-4.1,-23.8) -> SW_B21(-7.9,-21.7) -> TAN(-16.9,-6.4) -> JOIN(-13.2,0.0) -> FAF(0.0,0.0)
- `SW_B0F` (sup=2, edge=0.66, turn=0.42): SW_B0F0(26.5,-27.2) -> SW_M0(11.2,-14.8) -> TAN(-5.5,-8.3) -> RFJ1(-8.2,-3.5) -> JOIN(-4.0,0.0) -> FAF(0.0,0.0)
- `NW_B4` (sup=1, edge=0.88, turn=0.81): NW_B40(-33.4,-18.2) -> NW_M1(-10.6,-7.5) -> TAN(-7.8,-2.2) -> JOIN(-4.0,0.0) -> FAF(0.0,0.0)

### Validation Findings

- NW_B3: fit below thresholds after retries (max_dev=1.12 NM, edge_support=0.64, turn_support=0.27)
- SW_B2: fit below thresholds after retries (max_dev=0.85 NM, edge_support=0.75, turn_support=0.43)
- crossing_altitude: NW_B1: NW_B1 x NW_B3 cross at (-28.7, -24.4) NM with 337 ft separation < 1000 ft (NW_B3 at 13773 ft, NW_B1 at 13436 ft)

### Held-Out 20-Wave Replay Breakdown

| Wave | Kind | Complete | Off-chart | Fuel (kg) | Delay (s) | Crossings | Failure |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :--- |
| KDFW_18R_w001_nominal | nominal | True | 0 | 627.0 | 128.2 | 10 |  |
| KDFW_18R_w002_nominal | nominal | True | 0 | 1036.4 | 1141.9 | 7 |  |
| KDFW_18R_w003_nominal | nominal | True | 0 | 1105.6 | 813.9 | 10 |  |
| KDFW_18R_w004_nominal | nominal | True | 0 | 813.0 | 263.0 | 15 |  |
| KDFW_18R_w005_nominal | nominal | True | 0 | 718.5 | 42.7 | 15 |  |
| KDFW_18R_w006_nominal | nominal | True | 0 | 760.3 | 70.4 | 15 |  |
| KDFW_18R_w008_nominal | nominal | True | 0 | 892.7 | 505.1 | 10 |  |
| KDFW_18R_w009_nominal | nominal | True | 0 | 630.9 | 58.6 | 10 |  |
| KDFW_18R_w010_nominal | nominal | True | 0 | 920.2 | 790.5 | 4 |  |
| KDFW_18R_w011_nominal | nominal | True | 0 | 971.9 | 761.0 | 5 |  |
| KDFW_18R_w007_burst | burst | True | 0 | 1224.1 | 1281.7 | 8 |  |
| KDFW_18R_w041_burst | burst | True | 0 | 812.6 | 230.7 | 15 |  |
| KDFW_18R_w043_burst | burst | True | 0 | 723.4 | 302.9 | 15 |  |
| KDFW_18R_w044_burst | burst | True | 0 | 877.9 | 700.5 | 11 |  |
| KDFW_18R_w051_burst | burst | True | 0 | 854.2 | 359.3 | 11 |  |
| KDFW_18R_w053_burst | burst | True | 0 | 1162.9 | 1037.4 | 7 |  |
| KDFW_18R_w061_burst | burst | True | 0 | 656.3 | 264.2 | 15 |  |
| KDFW_18R_w062_burst | burst | True | 0 | 702.1 | 259.8 | 15 |  |
| KDFW_18R_w063_burst | burst | True | 0 | 745.5 | 284.7 | 15 |  |
| KDFW_18R_w069_burst | burst | False | 0 | - | - | - | beam emptied at step 4/6: a23138-1763586720: placing it leaves a later flight without a legal slot; no compatible assignment among the verified chart levers; missing 6 flights |

