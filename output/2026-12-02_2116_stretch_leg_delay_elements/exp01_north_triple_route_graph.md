# Experiment 1: Rung 5: KDFW North Triple Parallels (36L + 35C + 35R, all 4 entries) - route-graph extraction against the branch-list extraction

- **Runways**: 36L, 35C, 35R; entry fixes: NE, NW, SE, SW.
- **Waves**: 14 training (7 nominal + 7 burst), 16 disjoint held-out (8 nominal + 8 burst).
- **Phase 1** (shared by every extraction): feasible 14/14, MM status `full_bank`; settings as in `run_scaling_experiments.py` (explore_iters=10, mm_iters=6, lam_final=12.0, seed=0).
- **Chart sequencer**: turn-in at node, beam 2, entry capture 10 NM; the route graph also offers its delay elements as `stretch` levers.
- **Extraction wall time**: route graph 7 s without the training replay, 22 s with it; branch list 1261 s.
- **Delay elements**: the route graph charts, per entry fix, one stretch leg aimed at where the delayed Phase 1 tracks left their direct route (`delay_fit="evidence"`); the turn-on rule's trombone or dogleg is published behind it only where a training wave is incomplete without it.
- **Ablations**: `delay elements by the turn-on rule` charts a trombone or a dogleg from the turn-on angle alone (`delay_fit="rule"`); `two stretch legs per entry fix` also charts the second direction of the Phase 1 delay (`stretch_legs_per_entry=2`); `base routes only` strips every delay element.
- **Figure**: `fig_north_triple_charts.png`. **Monitor**: `monitor/north_triple/` (final Phase 1 state replayed from the cache, plus both charts).

## 1. Acceptance gates

Baseline for the paired gates: the deconflicted branch-list chart extracted from the same Phase 1 result.

| Gate | Target | Result | Verdict |
| :--- | :--- | :--- | :---: |
| Training completions kept | 14/14 | 14/14 (branch list 14/14) | pass |
| Held-out completions kept | every wave the branch list completes | 16/16 (branch list 13/16); lost: none; gained: test_burst_01_KDFW_36L_35C_35R_w044_burst, test_nom_06_KDFW_36L_35C_35R_w023_nominal, test_nom_07_KDFW_36L_35C_35R_w041_nominal | pass |
| Worst-wave `J_ops` increase, training | <= 10% | +5.9% over 14 paired waves | pass |
| Worst-wave `J_ops` increase, held-out | <= 10% | +4.1% over 13 paired waves | pass |
| Merge-eligible duplicate runs | 0 | 0 | pass |
| Same graph for shuffled input order | 3/3 shuffles | 3/3 identical (geometry, fix names, altitude windows and delay geometry, before the training replay) | pass |

## 2. Incomplete waves and off-chart interventions (reported separately)

| Chart | Training complete | Training off-chart flights | Held-out complete | Held-out incomplete | Held-out off-chart flights |
| :--- | :---: | :---: | :---: | :---: | :---: |
| Route graph | 14/14 (7/7 N, 7/7 B) | 0 | 16/16 (8/8 N, 8/8 B) | 0 | 0 |
| Route graph, delay elements by the turn-on rule | 14/14 (7/7 N, 7/7 B) | 0 | 16/16 (8/8 N, 8/8 B) | 0 | 0 |
| Route graph, two stretch legs per entry fix | 14/14 (7/7 N, 7/7 B) | 0 | 16/16 (8/8 N, 8/8 B) | 0 | 0 |
| Route graph, base routes only | 1/14 (0/7 N, 1/7 B) | 0 | 2/16 (2/8 N, 0/8 B) | 14 | 0 |
| Branch list (deconflicted) | 14/14 (7/7 N, 7/7 B) | 0 | 13/16 (6/8 N, 7/8 B) | 3 | 0 |
| Branch list (raw) | 13/14 (7/7 N, 6/7 B) | 0 | 11/16 (6/8 N, 5/8 B) | 5 | 0 |
| Hand-designed | 13/14 (7/7 N, 6/7 B) | 0 | 12/16 (5/8 N, 7/8 B) | 4 | 0 |

Incomplete on **Route graph, base routes only**:

- `train_burst_00_KDFW_36L_35C_35R_w015_burst` (training, burst): beam emptied at step 6/10: a22003-1768411914: placing it leaves a later flight without a legal slot; no compatible assignment among the verified chart levers; missing 10 flights
- `train_burst_01_KDFW_36L_35C_35R_w042_burst` (training, burst): beam emptied at step 5/10: a373b7-1771425618: placing it leaves a later flight without a legal slot; no compatible assignment among the verified chart levers; missing 10 flights
- `train_burst_02_KDFW_36L_35C_35R_w047_burst` (training, burst): beam emptied at step 5/10: a43d09-1771434477: placing it leaves a later flight without a legal slot; no compatible assignment among the verified chart levers; missing 10 flights
- `train_burst_03_KDFW_36L_35C_35R_w005_burst` (training, burst): beam emptied at step 2/10: a0ddfb-1768401838: placing it leaves a later flight without a legal slot; no compatible assignment among the verified chart levers; missing 10 flights
- `train_burst_04_KDFW_36L_35C_35R_w024_burst` (training, burst): beam emptied at step 2/10: a28036-1768426802: placing it leaves a later flight without a legal slot; no compatible assignment among the verified chart levers; missing 10 flights
- `train_burst_05_KDFW_36L_35C_35R_w002_nominal` (training, burst): beam emptied at step 5/10: aa0300-1768396349: no lever fits after 749s (4D sep conflict with a2e1c7-1768396632 (dh=2.10NM < 3.0NM, dv=797ft)); no compatible assignment among the verified chart levers; missing 10 flights
- `train_nom_00_KDFW_36L_35C_35R_w020_nominal` (training, nominal): beam emptied at step 6/10: ad4105-1768425211: no lever fits after 907s (4D sep conflict with a037b2-1768425410 (dh=2.65NM < 3.0NM, dv=1000ft)); no compatible assignment among the verified chart levers; missing 10 flights
- `train_nom_01_KDFW_36L_35C_35R_w022_nominal` (training, nominal): beam emptied at step 4/10: a0e607-1768425925: placing it leaves a later flight without a legal slot; no compatible assignment among the verified chart levers; missing 10 flights
- `train_nom_02_KDFW_36L_35C_35R_w037_nominal` (training, nominal): beam emptied at step 7/10: ad8895-1768442756: placing it leaves a later flight without a legal slot; no compatible assignment among the verified chart levers; missing 10 flights
- `train_nom_03_KDFW_36L_35C_35R_w039_nominal` (training, nominal): beam emptied at step 3/10: a5baa2-1768443884: placing it leaves a later flight without a legal slot; no compatible assignment among the verified chart levers; missing 10 flights
- `train_nom_04_KDFW_36L_35C_35R_w045_nominal` (training, nominal): beam emptied at step 5/10: a178de-1771433660: placing it leaves a later flight without a legal slot; no compatible assignment among the verified chart levers; missing 10 flights
- `train_nom_05_KDFW_36L_35C_35R_w034_nominal` (training, nominal): beam emptied at step 7/10: ad049a-1768441066: no lever fits after 867s (4D sep conflict with a66346-1768441381 (dh=2.30NM < 3.0NM, dv=952ft)); no compatible assignment among the verified chart levers; missing 10 flights
- `train_nom_06_KDFW_36L_35C_35R_w016_nominal` (training, nominal): beam emptied at step 6/10: aabc11-1768412750: placing it leaves a later flight without a legal slot; no compatible assignment among the verified chart levers; missing 10 flights
- `test_burst_00_KDFW_36L_35C_35R_w028_burst` (held-out, burst): beam emptied at step 3/10: a17527-1768434764: placing it leaves a later flight without a legal slot; no compatible assignment among the verified chart levers; missing 10 flights
- `test_burst_01_KDFW_36L_35C_35R_w044_burst` (held-out, burst): beam emptied at step 3/10: a67050-1771426492: placing it leaves a later flight without a legal slot; no compatible assignment among the verified chart levers; missing 10 flights
- `test_burst_02_KDFW_36L_35C_35R_w019_burst` (held-out, burst): beam emptied at step 4/10: ac5569-1768424763: placing it leaves a later flight without a legal slot; no compatible assignment among the verified chart levers; missing 10 flights
- `test_burst_03_KDFW_36L_35C_35R_w035_burst` (held-out, burst): beam emptied at step 2/10: a78246-1768441521: placing it leaves a later flight without a legal slot; no compatible assignment among the verified chart levers; missing 10 flights
- `test_burst_04_KDFW_36L_35C_35R_w033_nominal` (held-out, burst): beam emptied at step 6/10: a2ecec-1768440602: no lever fits after 811s (4D sep conflict with aaf60a-1768440824 (dh=0.02NM < 3.0NM, dv=638ft)); no compatible assignment among the verified chart levers; missing 10 flights
- `test_burst_05_KDFW_36L_35C_35R_w029_nominal` (held-out, burst): beam emptied at step 4/10: a14da8-1768435068: placing it leaves a later flight without a legal slot; no compatible assignment among the verified chart levers; missing 10 flights
- `test_burst_06_KDFW_36L_35C_35R_w032_nominal` (held-out, burst): beam emptied at step 6/10: aa06b7-1768440366: no lever fits after 824s (4D sep conflict with a114f4-1768440362 (dh=2.91NM < 3.0NM, dv=32ft)); no compatible assignment among the verified chart levers; missing 10 flights
- `test_burst_07_KDFW_36L_35C_35R_w043_nominal` (held-out, burst): beam emptied at step 7/10: a3c5fd-1771426257: no lever fits after 834s (4D sep conflict with a03ce6-1771426617 (dh=2.74NM < 3.0NM, dv=803ft)); no compatible assignment among the verified chart levers; missing 10 flights
- `test_nom_01_KDFW_36L_35C_35R_w014_nominal` (held-out, nominal): beam emptied at step 5/10: aa31ed-1768411553: no lever fits after 754s (4D sep conflict with a9cecf-1768411577 (dh=2.65NM < 3.0NM, dv=285ft)); no compatible assignment among the verified chart levers; missing 10 flights
- `test_nom_02_KDFW_36L_35C_35R_w001_nominal` (held-out, nominal): beam emptied at step 2/10: a2bdff-1768395935: placing it leaves a later flight without a legal slot; no compatible assignment among the verified chart levers; missing 10 flights
- `test_nom_03_KDFW_36L_35C_35R_w036_nominal` (held-out, nominal): beam emptied at step 7/10: a1dc2a-1768442247: placing it leaves a later flight without a legal slot; no compatible assignment among the verified chart levers; missing 10 flights
- `test_nom_04_KDFW_36L_35C_35R_w026_nominal` (held-out, nominal): beam emptied at step 7/10: a31d3b-1768428308: placing it leaves a later flight without a legal slot; no compatible assignment among the verified chart levers; missing 10 flights
- `test_nom_05_KDFW_36L_35C_35R_w031_nominal` (held-out, nominal): beam emptied at step 6/10: ad2ea4-1768439983: placing it leaves a later flight without a legal slot; no compatible assignment among the verified chart levers; missing 10 flights
- `test_nom_06_KDFW_36L_35C_35R_w023_nominal` (held-out, nominal): beam emptied at step 7/10: a5c4de-1768426505: placing it leaves a later flight without a legal slot; no compatible assignment among the verified chart levers; missing 10 flights

Incomplete on **Branch list (deconflicted)**:

- `test_burst_01_KDFW_36L_35C_35R_w044_burst` (held-out, burst): a67050-1771426492: chart has no branch for entry fix SE; missing 10 flights
- `test_nom_06_KDFW_36L_35C_35R_w023_nominal` (held-out, nominal): a353c6-1768426781: chart has no branch for entry fix NE; missing 10 flights
- `test_nom_07_KDFW_36L_35C_35R_w041_nominal` (held-out, nominal): a36636-1771424874: chart has no branch for entry fix SE; missing 10 flights

Incomplete on **Branch list (raw)**:

- `train_burst_04_KDFW_36L_35C_35R_w024_burst` (training, burst): beam emptied at step 8/10: a1a986-1768426667: no lever fits after 1018s (4D sep conflict with a23c5d-1768427200 (dh=2.16NM < 5.0NM, dv=570ft)); no compatible assignment among the verified chart levers; missing 10 flights
- `test_burst_01_KDFW_36L_35C_35R_w044_burst` (held-out, burst): a67050-1771426492: chart has no branch for entry fix SE; missing 10 flights
- `test_burst_04_KDFW_36L_35C_35R_w033_nominal` (held-out, burst): beam emptied at step 7/10: a9cb83-1768440744: placing it leaves a later flight without a legal slot; no compatible assignment among the verified chart levers; missing 10 flights
- `test_burst_05_KDFW_36L_35C_35R_w029_nominal` (held-out, burst): beam emptied at step 8/10: a2ba48-1768435178: placing it leaves a later flight without a legal slot; no compatible assignment among the verified chart levers; missing 10 flights
- `test_nom_06_KDFW_36L_35C_35R_w023_nominal` (held-out, nominal): a353c6-1768426781: chart has no branch for entry fix NE; missing 10 flights
- `test_nom_07_KDFW_36L_35C_35R_w041_nominal` (held-out, nominal): a36636-1771424874: chart has no branch for entry fix SE; missing 10 flights

Incomplete on **Hand-designed**:

- `train_burst_03_KDFW_36L_35C_35R_w005_burst` (training, burst): a71aa5-1768402156: entry is 13.0 NM from the nearest charted IF (entry_capture_nm=10.0); missing 10 flights
- `test_burst_01_KDFW_36L_35C_35R_w044_burst` (held-out, burst): a67050-1771426492: chart has no branch for entry fix SE; missing 10 flights
- `test_nom_04_KDFW_36L_35C_35R_w026_nominal` (held-out, nominal): a31d3b-1768428308: entry is 10.6 NM from the nearest charted IF (entry_capture_nm=10.0); missing 10 flights
- `test_nom_06_KDFW_36L_35C_35R_w023_nominal` (held-out, nominal): a353c6-1768426781: chart has no branch for entry fix NE; missing 10 flights
- `test_nom_07_KDFW_36L_35C_35R_w041_nominal` (held-out, nominal): a36636-1771424874: chart has no branch for entry fix SE; missing 10 flights

## 3. Structure

Edge length counts every distinct leg once. Distinct length at a tolerance drops track that runs within that distance and 25 deg of track already counted, so the gap to edge length is the residual overlap. Merge-eligible duplicates are pairs of runs that stay inside the hysteresis band (2 NM / 20 deg to start, 3 NM / 25 deg to continue) for at least 5 NM without being one shared leg.

| Chart | Itineraries | Itinerary NM | Edges | Edge NM | Distinct NM @1 | @2 | @3 | Residual overlap NM @1 / @2 / @3 | Shared fixes | Merge-eligible duplicates | Delay elements | Delay-element NM |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| Route graph | 15 | 732 | 33 | 267 | 179 | 163 | 157 | 88 / 105 / 111 | 14 | 0 | 9 | 356 |
| Route graph, delay elements by the turn-on rule | 15 | 732 | 33 | 267 | 179 | 163 | 157 | 88 / 105 / 111 | 14 | 0 | 8 | 203 |
| Route graph, two stretch legs per entry fix | 15 | 732 | 33 | 267 | 179 | 163 | 157 | 88 / 105 / 111 | 14 | 0 | 11 | 581 |
| Route graph, base routes only | 15 | 732 | 33 | 267 | 179 | 163 | 157 | 88 / 105 / 111 | 14 | 0 | 0 | 0 |
| Branch list (deconflicted) | 21 | 1104 | 79 | 958 | 573 | 444 | 372 | 385 / 514 / 586 | 10 | 66 | 0 | 0 |
| Branch list (raw) | 21 | 1104 | 73 | 958 | 574 | 446 | 375 | 384 / 512 / 583 | 10 | 66 | 0 | 0 |
| Hand-designed | 16 | 972 | 42 | 841 | 450 | 331 | 301 | 391 / 510 / 540 | 8 | 48 | 0 | 0 |

Residual overlap at 2 NM by part of the route (overlap NM of total NM). `runway` is the turn-on arc and final, which stay with their runway; `connector` is the track between the first leg and the tangent point; `entry` is the first leg from the gate:

| Chart | Entry | Connector | Runway |
| :--- | :---: | :---: | :---: |
| Route graph | 0 of 130 | 48 of 66 | 57 of 72 |
| Route graph, delay elements by the turn-on rule | 0 of 130 | 48 of 66 | 57 of 72 |
| Route graph, two stretch legs per entry fix | 0 of 130 | 48 of 66 | 57 of 72 |
| Route graph, base routes only | 0 of 130 | 48 of 66 | 57 of 72 |
| Branch list (deconflicted) | 240 of 463 | 112 of 285 | 162 of 210 |
| Branch list (raw) | 269 of 492 | 81 of 256 | 162 of 210 |
| Hand-designed | 354 of 572 | 114 of 215 | 42 of 54 |

Without the training replay the route graph carries 6 delay elements (266 NM of delay geometry); the published chart has 9 (356 NM), the difference being what the training replay added. Delay-element NM counts track farther than 1 NM from the base routes and from delay geometry already counted.

### Coverage

| Stream | Training flights | Held-out flights | Branch-list branches | Route-graph itineraries |
| :--- | :---: | :---: | :---: | :---: |
| `NE_35C` | 35 | 38 | 4 | 1 |
| `NE_35R` | 2 | 6 | 2 | 1 |
| `NE_36L` | 0 | 1 | 0 | 1 |
| `NW_35C` | 8 | 12 | 1 | 2 |
| `NW_35R` | 0 | 0 | 0 | 2 |
| `NW_36L` | 38 | 23 | 4 | 2 |
| `SE_35C` | 7 | 10 | 1 | 1 |
| `SE_35R` | 21 | 29 | 4 | 1 |
| `SE_36L` | 0 | 2 | 0 | 1 |
| `SW_35C` | 1 | 1 | 1 | 1 |
| `SW_35R` | 0 | 0 | 0 | 1 |
| `SW_36L` | 28 | 38 | 4 | 1 |

Training flights no gate captures: 0.

Extraction notes:

- turn_on_tier: NW_35C via gate NW2: extremal entries cannot fly the full high tier; no altitude window
- turn_on_tier: SE_35C via gate SE: extremal entries cannot fly the full high tier; no altitude window
- turn_on_tier: SW_35C via gate SW: extremal entries cannot fly the full high tier; no altitude window
- turn_on_tier: SW_35R via gate SW: extremal entries cannot fly the full low tier; window upstream of JOIN only
- stretch_leg: NE leg: 18 delayed track(s), 56% of their extra track within 10 deg of bearing 155 deg; along the base trunk, so the turn-on rule charts it
- stretch_leg: NW leg: 24 delayed track(s), 65% of their extra track within 10 deg of bearing -172 deg
- stretch_leg: SE leg: 9 delayed track(s), 51% of their extra track within 10 deg of bearing 76 deg
- stretch_leg: SW leg: 12 delayed track(s), 25% of their extra track within 10 deg of bearing -99 deg

### Itineraries (ordered fixes)

| Itinerary | Training flights | Length NM | Fixes |
| :--- | :---: | :---: | :--- |
| `NE_35C_R0` | 35 | 51.6 | NE > D4 > T4 > M5 > 35C_JOIN > 35C_FAF |
| `NE_35R_R0` | 2 | 51.5 | NE > D4 > T6 > M4 > 35R_JOIN > 35R_FAF |
| `NE_36L_R0` | 0 | 52.5 | NE > D4 > T2 > M2 > 36L_JOIN > 36L_FAF |
| `NW_35C_R0` | 8 | 53.6 | NW > M7 > D3 > T3 > M3 > 35C_JOIN > 35C_FAF |
| `NW_35R_R0` | 0 | 54.4 | NW > M7 > D3 > T1 > M1 > 35R_JOIN > 35R_FAF |
| `NW_36L_R0` | 37 | 52.8 | NW > M7 > D3 > T5 > M6 > 36L_JOIN > 36L_FAF |
| `NW_35C_R1` | 0 | 58.5 | NW2 > M7 > D3 > T3 > M3 > 35C_JOIN > 35C_FAF |
| `NW_35R_R1` | 0 | 59.3 | NW2 > M7 > D3 > T1 > M1 > 35R_JOIN > 35R_FAF |
| `NW_36L_R1` | 1 | 57.7 | NW2 > M7 > D3 > T5 > M6 > 36L_JOIN > 36L_FAF |
| `SE_35C_R0` | 7 | 39.0 | SE > D2 > M5 > 35C_JOIN > 35C_FAF |
| `SE_35R_R0` | 21 | 38.2 | SE > D2 > M4 > 35R_JOIN > 35R_FAF |
| `SE_36L_R0` | 0 | 40.3 | SE > D2 > M2 > 36L_JOIN > 36L_FAF |
| `SW_35C_R0` | 1 | 41.2 | SW > D1 > M3 > 35C_JOIN > 35C_FAF |
| `SW_35R_R0` | 0 | 41.9 | SW > D1 > M1 > 35R_JOIN > 35R_FAF |
| `SW_36L_R0` | 28 | 39.9 | SW > D1 > M6 > 36L_JOIN > 36L_FAF |

### Turn-on altitude tiers

Windows sit on the runway-locked tail of every route (tangent fix to JOIN): a ceiling for the low tier (3500 ft at JOIN, rising 250 ft per NM of track before it) and a floor 1100 ft above that ceiling for the high tier. A route whose extremal entries (9,000 ft and 15,000 ft) cannot fly the full window keeps it upstream of JOIN only, or drops it; those routes are listed under the extraction notes.

| Runway | Tier | Window at JOIN |
| :--- | :---: | :--- |
| 36L | low | at or below 3500 ft (5 of 5 itineraries) |
| 35C | high | at or above 4600 ft (2 of 5 itineraries) |
| 35R | low | at or below 3500 ft (4 of 5 itineraries) |

### Delay elements

| Element | Kind | Variants | Max extra track NM |
| :--- | :---: | :---: | :---: |
| `NE_35C_R0:trombone` | trombone | 4 | 14.5 |
| `NE_35R_R0:trombone` | trombone | 4 | 14.5 |
| `NE_36L_R0:trombone` | trombone | 4 | 14.5 |
| `NW_35C_R0+NW_35C_R1+NW_35R_R0+NW_35R_R1+NW_36L_R0+NW_36L_R1:leg` | leg | 4 | 23.5 |
| `NW_35C_R0+NW_35C_R1:trombone` | trombone | 4 | 18.7 |
| `NW_36L_R0+NW_36L_R1:trombone` | trombone | 4 | 18.7 |
| `SE_35C_R0+SE_35R_R0+SE_36L_R0:leg` | leg | 4 | 7.5 |
| `SW_35C_R0+SW_35R_R0+SW_36L_R0:leg` | leg | 4 | 16.9 |
| `SW_36L_R0:dogleg` | dogleg | 4 | 7.4 |

Training-replay decisions on the published chart:

- `NW_35C_R0+NW_35C_R1:trombone`: kept: flown in recovered wave(s) train_burst_02_KDFW_36L_35C_35R_w047_burst
- `NW_36L_R0+NW_36L_R1:trombone`: kept: flown in recovered wave(s) train_burst_02_KDFW_36L_35C_35R_w047_burst
- `SE_35R_R0:dogleg`: not published: not flown in any recovered training wave
- `SW_36L_R0:dogleg`: kept: flown in recovered wave(s) train_burst_02_KDFW_36L_35C_35R_w047_burst, train_nom_03_KDFW_36L_35C_35R_w039_nominal

## 4. Operational quality on the training waves (completed waves only)

| Chart | Complete | Mean fuel/wave kg | Mean fuel/flight kg | Mean delay s | P95 delay s | Mean `J_ops` | Co-altitude crossings/wave |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| Route graph | 14/14 | 1407.8 | 140.8 | 81.8 | 261.4 | 3083.9 | 11.2 |
| Route graph, delay elements by the turn-on rule | 14/14 | 1429.8 | 143.0 | 83.6 | 273.8 | 3169.2 | 12.1 |
| Route graph, two stretch legs per entry fix | 14/14 | 1424.5 | 142.5 | 74.8 | 246.1 | 2994.9 | 11.2 |
| Route graph, base routes only | 1/14 | 1205.0 | 120.5 | 44.0 | 119.6 | 2225.1 | 9.0 |
| Branch list (deconflicted) | 14/14 | 1600.0 | 160.0 | 110.4 | 389.2 | 3624.5 | 9.2 |
| Branch list (raw) | 13/14 | 1578.7 | 157.9 | 144.7 | 372.6 | 4244.9 | 12.4 |
| Hand-designed | 13/14 | 1874.4 | 187.4 | 187.2 | 429.7 | 5497.2 | 20.4 |

Each row averages over the waves that chart completes, so rows with different completion are not directly comparable; the paired table below is.

Paired `J_ops`, route graph against branch list (deconflicted), training:

| Wave | Branch list | Route graph | Change |
| :--- | :---: | :---: | :---: |
| `train_burst_00_KDFW_36L_35C_35R_w015_burst` | 3977.1 | 3811.1 | -4.2% |
| `train_burst_01_KDFW_36L_35C_35R_w042_burst` | 4186.8 | 4236.9 | +1.2% |
| `train_burst_02_KDFW_36L_35C_35R_w047_burst` | 4055.6 | 4296.0 | +5.9% |
| `train_burst_03_KDFW_36L_35C_35R_w005_burst` | 3615.9 | 3279.2 | -9.3% |
| `train_burst_04_KDFW_36L_35C_35R_w024_burst` | 4822.8 | 3284.4 | -31.9% |
| `train_burst_05_KDFW_36L_35C_35R_w002_nominal` | 3312.2 | 2853.8 | -13.8% |
| `train_burst_06_KDFW_36L_35C_35R_w009_nominal` | 2652.3 | 2124.6 | -19.9% |
| `train_nom_00_KDFW_36L_35C_35R_w020_nominal` | 4628.0 | 2741.3 | -40.8% |
| `train_nom_01_KDFW_36L_35C_35R_w022_nominal` | 3051.7 | 2748.7 | -9.9% |
| `train_nom_02_KDFW_36L_35C_35R_w037_nominal` | 3084.3 | 2665.4 | -13.6% |
| `train_nom_03_KDFW_36L_35C_35R_w039_nominal` | 3489.9 | 3038.5 | -12.9% |
| `train_nom_04_KDFW_36L_35C_35R_w045_nominal` | 3460.5 | 3131.6 | -9.5% |
| `train_nom_05_KDFW_36L_35C_35R_w034_nominal` | 3505.3 | 2282.8 | -34.9% |
| `train_nom_06_KDFW_36L_35C_35R_w016_nominal` | 2900.6 | 2680.0 | -7.6% |
| **sum of 14 paired waves** | 50743.1 | 43174.3 | -14.9% |

## 5. Operational quality on the held-out waves (completed waves only)

| Chart | Complete | Mean fuel/wave kg | Mean fuel/flight kg | Mean delay s | P95 delay s | Mean `J_ops` | Co-altitude crossings/wave |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| Route graph | 16/16 | 1385.4 | 138.5 | 83.9 | 293.1 | 3124.5 | 12.0 |
| Route graph, delay elements by the turn-on rule | 16/16 | 1399.8 | 140.0 | 88.5 | 320.5 | 3202.8 | 11.9 |
| Route graph, two stretch legs per entry fix | 16/16 | 1376.0 | 137.6 | 80.4 | 244.3 | 3041.9 | 11.5 |
| Route graph, base routes only | 2/16 | 1277.7 | 127.8 | 70.6 | 131.0 | 2756.2 | 10.5 |
| Branch list (deconflicted) | 13/16 | 1616.5 | 161.6 | 124.5 | 363.8 | 3819.6 | 8.4 |
| Branch list (raw) | 11/16 | 1549.1 | 154.9 | 137.6 | 363.1 | 4117.9 | 12.6 |
| Hand-designed | 12/16 | 1772.3 | 177.2 | 182.4 | 493.5 | 5341.6 | 20.8 |

Each row averages over the waves that chart completes, so rows with different completion are not directly comparable; the paired table below is.

Paired `J_ops`, route graph against branch list (deconflicted), held-out:

| Wave | Branch list | Route graph | Change |
| :--- | :---: | :---: | :---: |
| `test_burst_00_KDFW_36L_35C_35R_w028_burst` | 4459.7 | 3010.9 | -32.5% |
| `test_burst_02_KDFW_36L_35C_35R_w019_burst` | 3588.1 | 2719.0 | -24.2% |
| `test_burst_03_KDFW_36L_35C_35R_w035_burst` | 4775.1 | 4288.9 | -10.2% |
| `test_burst_04_KDFW_36L_35C_35R_w033_nominal` | 4951.0 | 5153.9 | +4.1% |
| `test_burst_05_KDFW_36L_35C_35R_w029_nominal` | 3555.2 | 3060.6 | -13.9% |
| `test_burst_06_KDFW_36L_35C_35R_w032_nominal` | 3452.1 | 2805.9 | -18.7% |
| `test_burst_07_KDFW_36L_35C_35R_w043_nominal` | 3644.0 | 2593.9 | -28.8% |
| `test_nom_00_KDFW_36L_35C_35R_w007_nominal` | 3230.8 | 2444.1 | -24.3% |
| `test_nom_01_KDFW_36L_35C_35R_w014_nominal` | 3539.4 | 2674.6 | -24.4% |
| `test_nom_02_KDFW_36L_35C_35R_w001_nominal` | 4454.8 | 4129.3 | -7.3% |
| `test_nom_03_KDFW_36L_35C_35R_w036_nominal` | 3016.5 | 2680.4 | -11.1% |
| `test_nom_04_KDFW_36L_35C_35R_w026_nominal` | 3514.6 | 3302.4 | -6.0% |
| `test_nom_05_KDFW_36L_35C_35R_w031_nominal` | 3473.5 | 2956.1 | -14.9% |
| **sum of 13 paired waves** | 49654.8 | 41820.0 | -15.8% |

## 6. Levers flown on the route graph (completed waves, both sets)

| Lever | Flights |
| :--- | :---: |
| full | 134 |
| trombone | 62 |
| leg | 52 |
| node | 27 |
| dogleg | 25 |

## 7. Static crossing-altitude findings

The validator reports every pair of itineraries whose paths cross with less than 1000 ft between their nominal profiles. Shared edges make one physical crossing appear once per pair of itineraries, so sites (findings within 1 NM) are counted too. Replay separation between flights is enforced by the sequencer regardless.

| Chart | Findings | Distinct sites |
| :--- | :---: | :---: |
| Route graph | 29 | 5 |
| Route graph, delay elements by the turn-on rule | 29 | 5 |
| Route graph, two stretch legs per entry fix | 29 | 5 |
| Route graph, base routes only | 29 | 5 |
| Branch list (deconflicted) | 37 | 15 |
| Branch list (raw) | 74 | 26 |
| Hand-designed | 27 | 18 |

Route-graph sites (x north, y west of the 36L final approach fix, NM; findings):

- (-8.1, 2.0): 5
- (-7.9, -4.3): 3
- (-7.8, 3.1): 8
- (-6.9, -1.2): 10
- (-5.9, -1.9): 3

The route graph separates the turn-ons by tier only. It has no per-crossing deconfliction: `deconflict_crossing_altitudes` edits one branch at a time and would split shared edges, so it was not applied. The remaining sites are crossings between two low-tier runways and between delay elements and inbound trunks.

## 8. Input-order invariance

The extraction (before the training replay) was repeated with the waves, the flights inside each wave, the feasible-wave list and the solution map shuffled.

| Shuffle seed | Same geometry and delay geometry | Same fix names |
| :---: | :---: | :---: |
| 1 | yes | yes |
| 2 | yes | yes |
| 3 | yes | yes |
