# Feature map: `src/mountaincarve/chart`

| Module | Plan | Status | Contents |
| :--- | :--- | :--- | :--- |
| `extract.py` | §4.2 | **done** | `TransitionGraph` (ordered 3D cell transitions & turn triples; never fuses crossing flows without observed turns), `ChartBranch`, `ProcedureChart`, RDP + RF arc simplification under prototype assumptions, `extract_chart` with replay-gated pruning |
| `sequencer.py` | §4.2, §6 M1 | **done** | `solve_wave_on_chart` with explicit `turn_in_node` vs `turn_in_distance` modes, strict chart-only hard feasibility gate, optional separately reported off-chart fallback, and `build_hand_designed_merge_chart` baseline |
| `polish.py` | §4.2 | **done** | `polish_chart`: derivative-free coordinate search over interior TF waypoint `(x, y)` coordinates preserving complete chart-only wave count |
