# Feature map: `src/mountaincarve/inner`

| Module | Plan | Status | Contents |
| :--- | :--- | :--- | :--- |
| `grammar.py` | §3.1 | **done** | `Speed`, `Vector`, `Arc` tokens, `EditChain` (≤2 tokens), `StabilizedJoin` |
| `cps.py` | §3.3 | **done** | `cps_candidates` (advance bound, deadlines, forced placement), `separation_time`, `target_slot` |
| `simulator.py` | §3.1, §3.3 | **done** | `build_edit_geometry` (IF/TF/RF + downwind/base + stabilized join), `nodes_to_flight_plan`, `StrangetideSimulator` (`simulate_many` C++ thread-pool batching, layered wind, cached nominal baselines & reachable windows) |
| `prescreen.py` | §3.3, §6 M0 | **done** | Stage 1 fast analytical kinematic pre-screen (`prescreen_candidates`) with asymmetric slot scoring and full-candidate Strangetide calibration (`calibrate_prescreen`) |
| `candidates.py` | §3.3, §5 | **done** | `generate_candidates`: 50% recycled from `MotifArchive` + 50% exploratory `SPEED`/`VECTOR`/`ARC`/extended-downwind edits |
| `sequencer.py` | §3.3 | **done** | `solve_wave`: priority-ordered CPS beam search with A* lookahead heuristic, 2-stage evaluation, tiered widening + `WideningEvent` logging, and 1-opt coordinate descent local refinement |
