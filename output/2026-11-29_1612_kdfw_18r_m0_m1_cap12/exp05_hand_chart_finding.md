# Experiment 5: Hand-designed chart finding

Levers = every (branch route x CAS) option that `chart_levers_for_flight` offers for every flight of the 6-wave bank (entry_capture_nm=12), simulated individually in Strangetide.

| Branch | Stream | Levers | Sim infeasible | Gate/keep-out fail | OK | Strangetide hard violation (most common) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| `NW_EXT` | NW | 100 | 0 | 0 | 100 | - |
| `NW_NOM` | NW | 100 | 3 | 0 | 97 | envelope.speed_limit leg 1 [kt] x3 (margin -0.71 to -0.08) |
| `SW_EXT` | SW | 95 | 16 | 0 | 79 | route.corridor leg 2 [NM] x16 (margin -0.04 to -0.01) |
| `SW_NOM` | SW | 95 | 0 | 0 | 95 | - |

## Geometry of the hand branches (compass track changes)

| Branch | Turn needed at entry to the first leg (deg) | Track change at interior nodes (deg) |
| :--- | :---: | :---: |
| `NW_NOM` | -3 | NWIN:+39, JOIN:+29 |
| `NW_EXT` | -43 | NWD1:+58, NWEIN:+21, JOIN:+29 |
| `SW_NOM` | -0 | SWDW:+102, SWIN:+35, JOIN:+29 |
| `SW_EXT` | -5 | SWEDW:+109, SWEIN:+34, JOIN:+29 |

## Entry-capture sensitivity of the hand chart (not part of the comparison)

The hand chart's IF sits at the median entry of the whole bank, so individual flights can be farther from it than from an extracted branch's IF.

| Wave | Chart-only complete, capture 12 NM (used) | Chart-only complete, capture 9 NM |
| :--- | :---: | :---: |
| `burst_00_KDFW_18R_w012_burst` | False | False |
| `burst_01_KDFW_18R_w134_burst` | True | True |
| `burst_02_KDFW_18R_w020_burst` | True | True |
| `nominal_00_KDFW_18R_w026_nominal` | True | True |
| `nominal_01_KDFW_18R_w144_nominal` | True | False |
| `nominal_02_KDFW_18R_w242_nominal` | True | False |

## Finding

Branches whose every lever is Strangetide-infeasible: none.

No branch is entirely infeasible in this bank. Branches with some infeasible levers lose specific (flight, CAS) options only; the violation column says why.

