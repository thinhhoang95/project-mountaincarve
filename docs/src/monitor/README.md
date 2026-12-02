# Feature map: `src/mountaincarve/monitor`

Live monitoring of Phase 1 / Phase 2 runs. The optimizer writes files; a local web
dashboard polls them. No extra dependencies (stdlib HTTP server, vanilla JS + canvas/SVG).

```powershell
uv run python scripts/run_phase1_monitored.py --extract       # or pass observer= yourself
uv run python -m mountaincarve.monitor --root output         # http://127.0.0.1:8765/
```

| Module | Status | Contents |
| :--- | :--- | :--- |
| `recorder.py` | **done** | `RunRecorder(run_dir, name=, sim=, meta=)`: `Phase1Observer` that writes `manifest.json` (env, grid, keep-outs, FAF gate, cost weights, Phase 1 + sequencer configs, planned schedule incl. MM steps, wave bank, status), appends `events.jsonl` (`run_start`, `iteration_start`, `wave_solved` with the full wave payload, `iteration_end`, `chart`, `table`, `note`, `status`, `error`) and writes `snapshots/iter_NNNN.json` per outer iteration (`rho`, `w_used`, recomputed `w_next`, all incumbent waves, cell-transition topology). Extras: `log_chart(chart, label)`, `log_table(title, rows)`, `note`, `set_status`. Context manager marks crashes `failed` / `interrupted`. Atomic writes; monitoring errors never break the run |
| `serialize.py` | **done** | JSON views: `clean` (dataclasses / numpy / inf→null), float32-base64 `encode_array`, `env_view`, `wave_bank_view`, `chain_view` (token list + `SPD 210kt@0s \| VEC +30°/8.0nm@30s \| JOIN 4.0nm/30°`), `traj_view` (≤160 samples), `wave_solution_view` (status, J_ops, toll = surrogate − J_ops, sequence, feasibility counts and reasons, widening events, per-flight chain / delay / fuel / trajectory), `topology_view` (ordered 3D cell transitions + visits), `chart_view` |
| `server.py` | **done** | `RunIndex` (finds every `manifest.json` with the monitor schema under `--root`), read-only API `/api/runs`, `/api/manifest`, `/api/events?offset=` (complete lines only, resumable byte offset), `/api/snapshot` (name-checked, no traversal); static files |
| `__main__.py` | **done** | `python -m mountaincarve.monitor --root --host --port` (also `mountaincarve-monitor`) |
| `static/` | **done** | Single-page dashboard (below) |

Hook points live in `outer/observer.py` and `run_phase1(..., observer=)`. Retry passes before
MM are reported as stages `retry_1` / `retry_2` (wave events only, no snapshot).

## Dashboard panels

- **Header**: run picker, status (running / stale after 5 min without events / finished /
  failed), stage, iteration k / planned, waves done this iteration, solves, sim calls, elapsed.
- **Airspace grid** (north-up or FAF frame): heatmap of occupancy `ρ`, price `w_k` used this
  iteration, next price `w_{k+1}`, or trail discount `max w − w`, per altitude band or
  aggregated, linear / log. Overlays: incumbent trajectories (by entry fix / wave / altitude,
  optional band clipping), latest live solve (dashed), cell-transition topology graph,
  Phase 2 chart branches (TF + RF arcs), keep-outs, FAF / threshold / stabilized final, range
  rings. Hover for cell values and flight samples; drag to pan, Ctrl+wheel to zoom; iteration
  scrubber with play and Live.
- **Sanity checks**: liveness, MM objective non-increasing, feasible coverage, tracks end in the
  FAF gate, independent keep-out re-check, FAF wake spacing, off-chart count, `ρ ≥ 0` and its
  mass, trail discount active (mean price on used cells < empty cells), widening events.
- **Outer loop convergence**: J̄ + penalty excess, raw total, J_ops vs penalty excess,
  feasible / infeasible per iteration, rel Δρ (log), accepted updates, motif archive size;
  stage shading.
- **Hyperparameter schedule**: λ, α, ε, σ, batch size, planned vs run.
- **Plan preview**: incumbent per wave (J_ops, toll, surrogate, Δ vs previous snapshot, delay,
  fuel, tokens, sims, widening, sequence); incomplete / infeasible waves in a separate table
  with counts and reasons (plan §3.2).
- **Wave detail**: per-flight edit chains and FAF times, FAF sequence strip (nominal → planned,
  gap vs wake minimum), altitude and CAS vs distance-to-FAF with the FAF gate.
- **Configuration**, **Phase 2 charts & result tables** (branches, pruning log, logged
  tables), **event feed**.

Structural offset tokens appear in the plan with their signed distance and along-track fraction.

Chart snapshots include transition and turn support, unassigned flights and geometry findings. For a route-graph chart they also carry the graph (fixes, edges, itineraries, delay elements) and each branch's delay variants; the map draws delay elements dashed and labels entry, merge and diverge fixes once, and the Phase 2 panel lists edges and delay elements. The monitored runner records chart-only replay failures and off-chart counts in their own table. Flight rows expose the frozen reference time.
