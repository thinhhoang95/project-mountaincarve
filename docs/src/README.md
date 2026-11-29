# Feature map: `src/mountaincarve`

Status legend: **done** (implemented and tested), *planned* (stub / not started). Section
numbers refer to [the implementation plan](../plans/1128_elaborted_implementation_for_tma_design.md).

| Module | Plan | Status | Contents |
| :--- | :--- | :--- | :--- |
| `_strangetide.py` | - | **done** | Locates and imports the staged strangetide package; source/build dir overrides |
| `frame.py` | §2, §6 M0 | **done** | `FafFrame`: bidirectional WGS-84 `(lat, lon)` <-> FAF `(x_nm, y_nm)` wrapper over `strangetide.geo.LocalTangentPlane` and heading conversions |
| `grid.py` | §2 | **done** | `Grid3D`: FAF-frame `(x, y)` cells and altitude bands; arc-length occupancy of a 3D polyline |
| `penalty.py` | §2, §4.1 | **done** | `PenaltyParams`, `GaussianSmoother` (self-adjoint per-band blur), `penalty_value`, `mm_weights` (`G^T`-exact), `surrogate_cost`, `mm_accept`, `ema_update` |
| `env.py` | §3.2, §6 M0 | **done** | `TmaEnvironment`, `KeepOutZone`, `FafGate`, `ArrivalFlight`, `ArrivalWave`, `Trajectory4D`, hard wave feasibility checker (`check_wave_feasibility`), 4D pairwise separation, `J_ops`, co-altitude crossing counter, `wave_occupancy` |
| `metrics.py` | §3.2, §6 M1 | **done** | `PolicyWaveEval`, `PolicySummary`, paired operational metrics, separate incomplete/off-chart reporting, upstream corridor consolidation (HHI / effective cells excluding mandatory final) |
| `inner/` | §3 | **done** | Edit grammar, CPS, Strangetide adapter & nominal cache, Stage 1 prescreen + calibration, candidate generator, CPS beam sequencer with tiered widening & 1-opt; see [inner/README.md](inner/README.md) |
| `outer/` | §4.1, §5 | **done** | `MotifArchive`, Stage A/B annealing schedule, two-stage Phase 1 outer loop (annealed exploration + fixed-objective monotone MM); see [outer/README.md](outer/README.md) |
| `chart/` | §4.2 | **done** | `TransitionGraph`, transition-preserving extraction + RDP/RF fitting + replay-gated pruning, chart-bound sequencer (`turn_in_node` / `turn_in_distance`) + hand-designed baseline, coordinate polish; see [chart/README.md](chart/README.md) |
| `adsb/` | - | **done** | OpenSky ADS-B download, arrival demand extraction, and real-data `ArrivalWave` / KDFW 18R environment builder (`waves.py`); see [adsb/README.md](adsb/README.md) |
