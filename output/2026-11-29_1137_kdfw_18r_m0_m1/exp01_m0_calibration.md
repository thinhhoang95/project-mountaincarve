# Experiment 1: Milestone 0 — KDFW 18R Direct-Flight Pressure & Prescreen Calibration

Waves evaluated: 6 (3 burst, 3 nominal; 2 streams: NW & SW into KDFW 18R).

## Unperturbed Direct-Flight Feasibility

| Wave | Kind | Flights | Mean Gap (s) | Feasible | Sim Fail | Gate Fail | Keep-Out | Sep Conflicts |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `burst_00_KDFW_18R_w012_burst` | burst | 7 | 44.8 | False | 0 | 0 | 0 | 4 |
| `burst_01_KDFW_18R_w019_burst` | burst | 7 | 53.1 | False | 0 | 0 | 0 | 7 |
| `burst_02_KDFW_18R_w037_burst` | burst | 7 | 53.5 | False | 0 | 0 | 0 | 6 |
| `nominal_00_KDFW_18R_w034_burst` | nominal | 7 | 72.8 | False | 0 | 0 | 0 | 3 |
| `nominal_01_KDFW_18R_w038_nominal` | nominal | 7 | 120.0 | False | 0 | 0 | 0 | 3 |
| `nominal_02_KDFW_18R_w027_nominal` | nominal | 7 | 139.2 | False | 0 | 0 | 0 | 1 |

## Stage 1 Kinematic Pre-Screen Calibration (Full-Candidate Strangetide Verification)

| Flight | Stream | Target Delay (s) | Total | Stage-1 Pass | True Feasible | Feasible in Stage-1 | Feasible in Top-6 | Top-6 Miss | Mean ETA Err (s) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `a37ea4-1762965808` | NW | 45.0 | 30 | 7 | 28 | 7 | 6 | False | 12.0 |
| `a70c67-1762965910` | NW | 45.0 | 30 | 7 | 28 | 7 | 6 | False | 12.0 |
| `abea11-1762966309` | SW | 45.0 | 30 | 2 | 17 | 0 | 0 | True | 19.7 |
| `a178de-1762966009` | NW | 45.0 | 30 | 7 | 28 | 7 | 6 | False | 11.3 |
