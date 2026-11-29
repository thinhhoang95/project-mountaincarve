# Experiment 5: Hand-designed chart finding

Levers = every (branch route x CAS) option that `chart_levers_for_flight` offers for every flight of the 6-wave bank (entry_capture_nm=9), simulated individually in Strangetide.

| Branch | Stream | Levers | Sim infeasible | Gate/keep-out fail | OK | Strangetide hard violation (most common) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| `NW_EXT` | NW | 90 | 90 | 0 | 0 | route.corridor leg 1 [NM] x90 (margin -7.04 to -5.22) |
| `NW_NOM` | NW | 90 | 3 | 0 | 87 | envelope.speed_limit leg 1 [kt] x3 (margin -0.71 to -0.08) |
| `SW_EXT` | SW | 95 | 16 | 0 | 79 | route.corridor leg 2 [NM] x16 (margin -0.04 to -0.01) |
| `SW_NOM` | SW | 95 | 0 | 0 | 95 | - |

## Geometry of the hand branches (compass track changes)

| Branch | Turn needed at entry to the first leg (deg) | Track change at interior nodes (deg) |
| :--- | :---: | :---: |
| `NW_NOM` | -3 | NWIN:+39, JOIN:+29 |
| `NW_EXT` | -172 | NWD1:+157, NWEIN:+44, JOIN:+29 |
| `SW_NOM` | -0 | SWDW:+102, SWIN:+35, JOIN:+29 |
| `SW_EXT` | -5 | SWEDW:+109, SWEIN:+34, JOIN:+29 |

## Entry-capture sensitivity of the hand chart (not part of the comparison)

The hand chart's IF sits at the median entry of the whole bank, so individual flights can be farther from it than from an extracted branch's IF.

| Wave | Chart-only complete, capture 9 NM (used) | Chart-only complete, capture 12 NM |
| :--- | :---: | :---: |
| `burst_00_KDFW_18R_w012_burst` | False | False |
| `burst_01_KDFW_18R_w134_burst` | True | True |
| `burst_02_KDFW_18R_w020_burst` | False | False |
| `nominal_00_KDFW_18R_w026_nominal` | True | True |
| `nominal_01_KDFW_18R_w144_nominal` | False | True |
| `nominal_02_KDFW_18R_w242_nominal` | False | True |

## Finding

Branches whose every lever is Strangetide-infeasible: `NW_EXT`.

`NW_EXT` is never flyable. Its second fix is `(mx - 5, my + side * 6)`, which lies behind the entry point (further out and away from the final), so the first leg points away from the entry heading and the next leg turns back by a near-reversal at that fix (turn columns in the geometry table). Strangetide cannot capture the corridor and reports a hard route-corridor violation on that leg (see the violation column). This is a bug in `build_hand_designed_merge_chart` (library, not changed here). The hand baseline therefore has one usable NW branch, which makes it a weaker baseline than intended; read its chart-only result with that in mind.

