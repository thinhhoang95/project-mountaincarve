# Stretch-Leg Delay Elements Batch (2026-12-02_2116)

Follow-up to `output/2026-12-02_1819_route_graph_extraction/`. The route graph's base routes are unchanged. What changes is where its delay elements go: instead of choosing a trombone or a dogleg from the turn-on angle, the extraction charts, per entry fix, one stretch leg aimed at where the delayed Phase 1 tracks left their direct route (`delay_fit="evidence"`, `chart/graph.py`). The rule's trombone or dogleg is published behind a fitted leg only where a training wave is incomplete without it.

Same rung (KDFW north triple, 36L + 35C + 35R, all 4 entries), same cached Phase 1 result and same branch-list baseline as the previous batch; chart sequencer beam 2.

Incomplete/infeasible waves and off-chart interventions are reported separately from fuel, delay, and `J_ops` metrics (plan §3.2).

## Experiments

| # | Experiment | Report | Outcome |
| :---: | :--- | :--- | :--- |
| 1 | North triple: route graph with fitted stretch legs against the branch list, the rule-based delay elements and a two-leg variant | [exp01_north_triple_route_graph.md](exp01_north_triple_route_graph.md) | all 6 acceptance gates pass |

## 1. Acceptance gates (experiment 1)

Baseline for the paired gates: the deconflicted branch-list chart.

| Gate | Target | Fitted legs (this batch) | Turn-on rule (previous default) |
| :--- | :--- | :--- | :--- |
| Training completions kept | 14/14 | 14/14, pass | 14/14, pass |
| Held-out completions kept | the 13 waves the branch list completes | 16/16, none lost, 3 gained, pass | 16/16, pass |
| Worst-wave `J_ops` increase, training | <= 10% | +5.9% (`w047_burst`), pass | +15.7% (`w015_burst`), **FAIL** |
| Worst-wave `J_ops` increase, held-out | <= 10% | +4.1% (`w033`), pass | -0.5%, pass |
| Merge-eligible duplicate runs | 0 | 0, pass | 0, pass |
| Same graph for shuffled input order | identical | 3/3 shuffles identical, pass | 3/3, pass |

## 2. Incomplete waves and off-chart interventions

| Chart | Training complete | Held-out complete | Off-chart flights (training / held-out) |
| :--- | :---: | :---: | :---: |
| Route graph (fitted stretch legs) | 14/14 | 16/16 | 0 / 0 |
| Route graph, delay elements by the turn-on rule | 14/14 | 16/16 | 0 / 0 |
| Route graph, two stretch legs per entry fix | 14/14 | 16/16 | 0 / 0 |
| Route graph, base routes only | 1/14 | 2/16 | 0 / 0 |
| Branch list (deconflicted) | 14/14 | 13/16 | 0 / 0 |
| Branch list (raw) | 13/14 | 11/16 | 0 / 0 |
| Hand-designed | 13/14 | 12/16 | 0 / 0 |

With the fitted legs alone, one training burst wave (`train_burst_02 ... w047_burst`) was incomplete: NW traffic on the new west leg and SW traffic converge on 36L from the same side. The training replay recovered it by publishing the rule's NW trombones (35C and 36L) and the SW dogleg (36L) as well. No hold was needed.

## 3. Delay elements

| Entry fix | Phase 1 evidence | Charted |
| :--- | :--- | :--- |
| NW | 24 delayed tracks; 65% of their extra track within 10 deg of one bearing (south along the west side) | one leg (4 turn-in points, shared by NW and NW2 and all three runways), plus trombones to 35C and 36L from the replay |
| SE | 9 tracks; 51% on one bearing | one leg |
| SW | 12 tracks; 25% on the best bearing (scattered) | one leg (along the south, then a long final), plus a dogleg to 36L from the replay |
| NE | 18 tracks; 56% on one bearing, which is the base trunk extended | trombones, as before |

| Chart | Itineraries | Edges | Edge NM | Merge-eligible duplicates | Delay elements | Delay-element NM |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| Route graph (fitted stretch legs) | 15 | 33 | 267 | 0 | 9 | 356 |
| Route graph, delay elements by the turn-on rule | 15 | 33 | 267 | 0 | 8 | 203 |
| Route graph, two stretch legs per entry fix | 15 | 33 | 267 | 0 | 11 | 581 |
| Branch list (deconflicted) | 21 | 79 | 958 | 66 | 0 | 0 |

Before the training replay the fitted chart has 6 delay elements (266 NM); the replay added 3 (to 356 NM).

## 4. Operational quality (completed waves only)

| Chart | Set | Complete | Fuel/flight kg | Mean delay s | Mean `J_ops` | Co-altitude crossings/wave |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: |
| Route graph (fitted stretch legs) | training | 14/14 | 140.8 | 81.8 | 3083.9 | 11.2 |
| Route graph, turn-on rule | training | 14/14 | 143.0 | 83.6 | 3169.2 | 12.1 |
| Route graph, two legs | training | 14/14 | 142.5 | 74.8 | 2994.9 | 11.2 |
| Branch list (deconflicted) | training | 14/14 | 160.0 | 110.4 | 3624.5 | 9.2 |
| Route graph (fitted stretch legs) | held-out | 16/16 | 138.5 | 83.9 | 3124.5 | 12.0 |
| Route graph, turn-on rule | held-out | 16/16 | 140.0 | 88.5 | 3202.8 | 11.9 |
| Route graph, two legs | held-out | 16/16 | 137.6 | 80.4 | 3041.9 | 11.5 |
| Branch list (deconflicted) | held-out | 13/16 | 161.6 | 124.5 | 3819.6 | 8.4 |

Paired `J_ops` sum, fitted legs against branch list: -14.9% over the 14 training waves and -15.8% over the 13 held-out waves both complete (turn-on rule: -12.6% and -12.6%). Rows with different completion are not directly comparable; the paired sums are.

Levers flown on the fitted chart (completed waves, both sets): 134 full route, 62 trombone, 52 leg, 27 turn-in at node, 25 dogleg.

## 5. Limits of this batch

- **The chart did not get simpler.** Delay geometry grew from 203 NM to 356 NM, because the replay kept three rule elements next to the fitted legs. The area south of the field is as busy as before.
- **Co-altitude crossings barely moved**: 11.2 per training wave (12.1 with the rule) and 12.0 per held-out wave (11.9). They stay above the deconflicted branch list (9.2 and 8.4). The worst-wave gate now passes because cost fell, not because crossings did. Static crossing findings are unchanged (29 at 5 sites).
- **The second Phase 1 direction is not in the default chart.** For NW that is the wide swing west (21% of the extra track). The two-leg variant charts it and costs about 3% less again, at 581 NM of delay geometry.
- **The gain over the rule is modest**: about 2.5% lower mean `J_ops` on both sets.
- **Choices were made on the training replay only** (one leg per entry fix, the 20% evidence threshold, the fallback); the held-out waves were evaluated once, after those were fixed.
- **One rung, one Phase 1 seed.** The dashboard was not re-checked in a browser for this batch.

## Files

| Path | Contents |
| :--- | :--- |
| [exp01_north_triple_route_graph.md](exp01_north_triple_route_graph.md) | full report: gates, per-wave failure reasons, structure, coverage, extraction notes, delay elements and replay decisions, paired `J_ops`, crossing sites, shuffle test |
| [fig_north_triple_charts.png](fig_north_triple_charts.png) | branch list, route graph with rule-based delay elements, route graph with fitted legs |
| `summary_north_triple.json` | every number in the report, machine-readable |
| `monitor/north_triple/` | dashboard run (final Phase 1 state replayed from the cache, plus both charts) |
| `cache/` | Phase 1 and branch-list pickles copied from the previous batch; route-graph and evaluation pickles of this one |
| `logs/` | stage log |

## Reproduce

```bash
source scripts/env.sh
uv run python scripts/run_route_graph_experiment.py --out output/2026-12-02_2116_stretch_leg_delay_elements --stages graph
```

With the cache present only the report is rebuilt; delete `cache/graph_north_triple.pkl` and `cache/eval_*graph*` to re-extract and re-evaluate.
