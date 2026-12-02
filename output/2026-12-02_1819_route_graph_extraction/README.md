# Route-Graph Phase 2 Extraction Batch (2026-12-02_1819)

Phase 2 rebuilt as a graph-first extraction (`chart/graph.py::extract_route_graph`): one flyable base route per required entry-runway pair, shared edges instead of near-duplicate branches, and delay kept in separate elements (one stretch leg per trunk, a hold only where the training replay still shows a deficit). It is compared with the branch-list extraction (`extract_chart` + `deconflict_crossing_altitudes`) on the KDFW north triple (36L + 35C + 35R, all 4 entries), both built from the **same Phase 1 result** and replayed by the same chart sequencer (beam 2).

Incomplete/infeasible waves and off-chart interventions are reported separately from fuel, delay, and `J_ops` metrics (plan §3.2).

## Experiments

| # | Experiment | Report | Outcome |
| :---: | :--- | :--- | :--- |
| 1 | North triple: route graph against the branch list, with three ablations | [exp01_north_triple_route_graph.md](exp01_north_triple_route_graph.md) | 5 of 6 acceptance gates pass; the training worst-wave `J_ops` gate fails (+15.7% on one wave) |

## 1. Acceptance gates (experiment 1)

Baseline for the paired gates: the deconflicted branch-list chart.

| Gate | Target | Result | Verdict |
| :--- | :--- | :--- | :---: |
| Training completions kept | 14/14 | 14/14 | pass |
| Held-out completions kept | the 13 waves the branch list completes | 16/16, none lost, 3 gained | pass |
| Worst-wave `J_ops` increase, training | <= 10% | +15.7% (`w015_burst`); every other wave <= +1.5% | **FAIL** |
| Worst-wave `J_ops` increase, held-out | <= 10% | -0.5% over 13 paired waves | pass |
| Merge-eligible duplicate runs | 0 | 0 (branch list: 66) | pass |
| Same graph for shuffled input order | identical | 3/3 shuffles identical | pass |

## 2. Incomplete waves and off-chart interventions

| Chart | Training complete | Held-out complete | Off-chart flights (training / held-out) |
| :--- | :---: | :---: | :---: |
| Route graph | 14/14 | 16/16 | 0 / 0 |
| Route graph, delay elements pruned on training replay | 14/14 | 15/16 | 0 / 0 |
| Route graph, no turn-on altitude tiers | 14/14 | 16/16 | 0 / 0 |
| Route graph, base routes only | 1/14 | 2/16 | 0 / 0 |
| Branch list (deconflicted) | 14/14 | 13/16 | 0 / 0 |
| Branch list (raw) | 13/14 | 11/16 | 0 / 0 |
| Hand-designed | 13/14 | 12/16 | 0 / 0 |

The three held-out waves the branch list misses have a flight on an entry-runway pair that was unseen in training (`NE_36L`, `SE_36L`); the route graph charts every required pair. The pruned ablation loses one held-out burst wave (`w029`). Per-wave failure reasons are in the report.

## 3. Structure

| Chart | Itineraries | Edges | Edge NM | Distinct NM @1 / @2 / @3 | Residual overlap NM @1 / @2 / @3 | Merge-eligible duplicates | Delay elements (NM) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| Route graph | 15 | 33 | 267 | 179 / 163 / 157 | 88 / 105 / 111 | 0 | 8 (203) |
| Branch list (deconflicted) | 21 | 79 | 958 | 573 / 444 / 372 | 385 / 514 / 586 | 66 | 0 |
| Hand-designed | 16 | 42 | 841 | 450 / 331 / 301 | 391 / 510 / 540 | 48 | 0 |

The route graph's residual overlap at 2 NM sits in the connectors (48 of 66 NM) and the runway-locked turn-ons and finals (57 of 72 NM), where three parallel runways 1.5 NM and 2.3 NM apart cannot be drawn farther apart; none of it is on the entry legs (0 of 130 NM).

## 4. Operational quality (completed waves only)

| Chart | Set | Complete | Fuel/flight kg | Mean delay s | Mean `J_ops` | Co-altitude crossings/wave |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: |
| Route graph | training | 14/14 | 143.0 | 83.6 | 3169.2 | 12.1 |
| Branch list (deconflicted) | training | 14/14 | 160.0 | 110.4 | 3624.5 | 9.2 |
| Route graph | held-out | 16/16 | 140.0 | 88.5 | 3202.8 | 11.9 |
| Branch list (deconflicted) | held-out | 13/16 | 161.6 | 124.5 | 3819.6 | 8.4 |

Paired `J_ops` sum, route graph against branch list: -12.6% over the 14 training waves and -12.6% over the 13 held-out waves both complete. Rows with different completion are not directly comparable; the paired sums are.

Ablations: without turn-on altitude tiers mean `J_ops` rises to 3673 (training) and 3615 (held-out) at the same completion; without delay elements almost no wave completes.

## 5. Limits of this batch

- **One gate fails.** `train_burst_00 ... w015_burst` costs +15.7% on the route graph, mostly from more in-wave co-altitude crossings. The route graph has only two turn-on tiers and no per-crossing altitude deconfliction; `deconflict_crossing_altitudes` edits one branch at a time and would split shared edges, so it was not applied.
- **In-wave co-altitude crossings are higher** than on the deconflicted branch list (12.1 against 9.2 per training wave), although static findings fall on fewer sites (5 against 15).
- **Held-out results informed two defaults.** Keeping all delay elements (`prune_delay_elements=False`) and gating each route's tier by flyability were chosen after seeing held-out replays, so the held-out numbers are not blind for those two choices.
- **One rung, one Phase 1 seed.** Thresholds (hysteresis band, tier ceiling and slope) were set on the KDFW north triple only.
- **No hold was published**: the training replay completed every wave without one.

## Files

| Path | Contents |
| :--- | :--- |
| [exp01_north_triple_route_graph.md](exp01_north_triple_route_graph.md) | full report: gates, per-wave failure reasons, structure, coverage, itineraries, tiers, delay elements, paired `J_ops`, crossing sites, shuffle test |
| [fig_north_triple_charts.png](fig_north_triple_charts.png) | branch list and route graph side by side over the Phase 1 tracks |
| `summary_north_triple.json` | every number in the report, machine-readable |
| `monitor/north_triple/` | dashboard run (final Phase 1 state replayed from the cache, plus both charts) |
| `cache/` | Phase 1, branch-list, route-graph and evaluation pickles |
| `logs/` | stage logs |

## Reproduce

```bash
source scripts/env.sh
uv run python scripts/run_route_graph_experiment.py --out output/2026-12-02_1819_route_graph_extraction --stages phase1 legacy graph
```

With the cache present only the report is rebuilt; delete `cache/graph_north_triple.pkl` and `cache/eval_*` to re-extract and re-evaluate.
