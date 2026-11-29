# Feature map: `src/mountaincarve`

Status legend: **done** (implemented and tested), *planned* (stub / not started). Section
numbers refer to [the implementation plan](../plans/1128_elaborted_implementation_for_tma_design.md).

| Module | Plan | Status | Contents |
| :--- | :--- | :--- | :--- |
| `_strangetide.py` | - | **done** | Locates and imports the staged strangetide package; source/build dir overrides |
| `grid.py` | §2 | **done** | `Grid3D`: FAF-frame `(x, y)` cells and altitude bands; arc-length occupancy of a 3D polyline |
| `penalty.py` | §2, §4.1 | **done** | `PenaltyParams`, `GaussianSmoother` (self-adjoint per-band blur), `penalty_value`, `mm_weights` (`G^T`-exact), `surrogate_cost`, `mm_accept`, `ema_update` |
| `inner/grammar.py` | §3.1 | **done** | `Speed`, `Vector`, `Arc` tokens, `EditChain` (≤2 tokens), `StabilizedJoin` |
| `inner/cps.py` | §3.3 | **done** | `cps_candidates` (advance bound, deadlines, forced placement), `separation_time`, `target_slot` |
| `inner/` | §3.3 | *planned* | Baseline nominal pass and reachable windows, Stage 1 kinematic pre-screen, Stage 2 strangetide verification with widening + logging, beam search, 1-opt pass |
| `outer/` | §4.1, §5 | *planned* | Annealed exploration, fixed-objective MM stage, motif archive, annealing schedule, wave bank with CRN |
| `chart/` | §4.2 | *planned* | Transition-preserving extraction, replay-gated pruning, TF/RF fitting, chart-bound sequencer, polish |
| `adsb/` | - | **done** | OpenSky ADS-B download (hourly state vectors) and arrival demand (entry point/time, runway, landing time); see [adsb/README.md](adsb/README.md) |
| `frame` / keep-outs / feasibility | §6 M0 | *planned* | FAF-frame wrapper over strangetide geodesy, departure keep-out polygons, hard wave feasibility checker |
