# Experiment 1: Merge-Tree Chart Extraction on 1726 Priced Bank

- Extracted branches: **7** (unassigned source flights: **1**)
- In-sample chart-only completion: **3/6**, off-chart interventions: **0**
- Held-out unseen completion: **9/11** (**6/6 nominal, 3/5 burst**), off-chart interventions: **0**

## Extracted tree branches

- `NW_B0` (sup=18, edge=0.74, turn=0.73): NW_B00(-21.7,-31.2) -> NW_M1(-16.5,-20.4) -> TAN(-7.9,-2.4) -> JOIN(-4.0,0.0) -> FAF(0.0,0.0)
- `NW_B1` (sup=2, edge=0.87, turn=0.75): NW_B10(-29.0,-24.6) -> NW_M1(-16.5,-20.4) -> TAN(-7.9,-2.4) -> JOIN(-4.0,0.0) -> FAF(0.0,0.0)
- `NW_B2` (sup=2, edge=0.71, turn=0.60): NW_B20(-21.7,-31.2) -> NW_B21(-23.9,-2.1) -> NW_B22(-21.5,-0.7) -> TAN(-7.0,-0.1) -> JOIN(-4.0,0.0) -> FAF(0.0,0.0)
- `SW_B0` (sup=9, edge=0.78, turn=0.61): SW_B00(26.5,-27.2) -> SW_M0(17.9,-22.1) -> TAN(-6.2,-8.0) -> JOIN(-4.0,0.0) -> FAF(0.0,0.0)
- `SW_B1` (sup=2, edge=0.59, turn=0.28): SW_B10(30.7,-22.4) -> SW_B11(-0.0,-20.7) -> TAN(-15.4,-7.5) -> JOIN(-12.7,0.0) -> FAF(0.0,0.0)
- `SW_B0F` (sup=5, edge=0.73, turn=0.53): SW_B0F0(30.7,-22.4) -> SW_M0(17.9,-22.1) -> TAN(-6.2,-8.0) -> JOIN(-4.0,0.0) -> FAF(0.0,0.0)
- `NW_B5` (sup=1, edge=0.79, turn=0.55): NW_B50(-29.0,-24.6) -> NW_B51(-20.1,-2.0) -> TAN(-9.1,-0.4) -> JOIN(-4.0,0.0) -> FAF(0.0,0.0)

## Validation findings

- NW: 1 flight(s) unassigned (exceeded 4 branches/stream)
- SW_B1: fit below thresholds after retries (max_dev=0.89 NM, edge_support=0.59, turn_support=0.28)
- crossing_altitude: NW_B1: NW_B1 x NW_B2 cross at (-22.4, -22.4) NM with 153 ft separation < 1000 ft (NW_B2 at 11356 ft, NW_B1 at 11509 ft)
- crossing_altitude: NW_B2: NW_B2 x SW_B1 cross at (-14.4, -0.4) NM with 65 ft separation < 1000 ft (SW_B1 at 6626 ft, NW_B2 at 6690 ft)
- crossing_altitude: NW_B2: NW_B2 x NW_B5 cross at (-23.3, -10.2) NM with 415 ft separation < 1000 ft (NW_B5 at 10268 ft, NW_B2 at 9852 ft)
- crossing_altitude: SW_B1: SW_B1 x NW_B5 cross at (-15.8, -1.4) NM with 285 ft separation < 1000 ft (NW_B5 at 6731 ft, SW_B1 at 7016 ft)

## In-sample replay (6 waves)

| Wave | Complete | Off-chart | Failure |
| :--- | :---: | :---: | :--- |
| burst_00_KDFW_18R_w023_burst | True | 0 |  |
| burst_01_KDFW_18R_w038_burst | False | 0 | a71337-1762989432: entry is 7.8 NM from the nearest charted IF (entry_capture_nm=6.0); missing 6 flights |
| burst_02_KDFW_18R_w014_burst | False | 0 | beam emptied at step 5/6: a178de-1762966009: placing it leaves a later flight without a legal slot; no compatible assignment among the verified chart levers; missing 6 flights |
| nominal_00_KDFW_18R_w020_burst | False | 0 | beam emptied at step 5/6: a313bf-1762975026: placing it leaves a later flight without a legal slot; no compatible assignment among the verified chart levers; missing 6 flights |
| nominal_01_KDFW_18R_w016_nominal | True | 0 |  |
| nominal_02_KDFW_18R_w000_nominal | True | 0 |  |
