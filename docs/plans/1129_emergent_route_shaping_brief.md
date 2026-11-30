# Brief: make arrival procedures emerge (two-scale doglegs over a flyable base route)

## Context

mountaincarve designs TMA arrival procedures by trail formation (plan:
`docs/plans/1128_Automated_Procedure_Design.md`, `1128_elaborted_implementation_for_tma_design.md`).
- **Phase 1** solves each ADS-B arrival wave (KDFW 18R, NW + SW entry streams) with a per-flight
  edit chain (`inner/grammar.py`: ≤2 tokens of SPEED / VECTOR / ARC + a stabilized join).
- A concave occupancy price `w = G^T[λα(Gρ+ε)^(α−1)]` makes shared airspace cheaper. The outer
  loop anneals λ, α, ε, σ, then runs fixed-objective MM.
- **Phase 2** extracts a chart from the converged tracks.

Only each flight's entry point, time, altitude and speed come from ADS-B. Every route is
synthetic and flown in Strangetide. A live dashboard
(`uv run python -m mountaincarve.monitor --root output`) shows prices, occupancy, tracks,
topology, convergence and the plan per wave.

**Nothing is working yet:**

- **Routes don't move.** In the smoke batches (`output/2026-11-29_1240_*`, `..._1741_*`),
  incumbents barely change across iterations and MM accepts 0–1 updates. The zero-edit chain
  usually wins.
- **Burst waves stay infeasible** ("missing 6 flights") in every iteration.
- **The emergent-looking shape was hard-coded.** The downwind/base pattern came from the
  default route.
- **The direct default is often unflyable.** An uncommitted change in the main checkout routes
  the default entry → intercept point → join → FAF. From SW entries that needs a 120–135° turn
  at 275 kt, which breaks Strangetide's 1 NM route corridor (40/102 flyable at a 30° join,
  0/102 at 20°). Two tests fail because of it (`test_pipeline_kdfw` MM cohort ≥2;
  `test_prescreen` SW ETA error 10.46 s against a 10 s limit).
- **Remaining built-in priors:**
  - a fixed intercept point 4.5 NM before the join, on the aircraft's side;
  - the initial heading, every VECTOR angle and every token start are measured from the
    default route;
  - delay is measured against the default route's FAF time (`env.flight_ops_cost`), which is
    now often an unflyable route;
  - hand-written candidate menus and a dogleg template (`inner/candidates.py:97-143`);
  - fixed probe shapes in `get_wave_nominals`;
  - an intercept fix inserted by Phase 2 extraction.

## Goal

Start every flight on the simplest **flyable** route that encodes only physics and rules, not
procedure shapes. Then let edits reshape it so stream structure (downwinds, trombones, merges)
emerges from the price field, and make the framework actually converge on real waves.

Allowed knowledge:
- aircraft performance (R_min at the planned CAS, descent capability);
- the stabilized final (≥4 NM, intercept ≤30°) and the FAF gate;
- keep-outs, wake and radar separation.

Not allowed: entry-specific or shape templates (downwind points, base points, dogleg recipes),
or thresholds tuned until a test passes.

## Design to develop (adapt where evidence says otherwise)

1. **Flyable base route.** Entry → the shortest turn-feasible path onto the extended final.
   Example: a Dubins-style path at R_min(CAS) ending on an intercept pose that meets the join
   rule, with turns as RF arcs, so there is no fixed intercept point and no fly-by corner. It
   may still be too short to descend; adding track miles is the edits' job.
2. **Two-scale edits.**
   - *Structural doglegs:* 1–2 lateral waypoints defined relative to the base route, e.g.
     along-track fraction s ∈ (0,1) and signed offset d up to ~25 NM. These are what create
     coarse patterns.
   - *Tactical tokens:* the existing small VECTOR / SPEED / ARC edits, kept for sequencing and
     conflict resolution.
   - Measure every token against the edited route, not a default heading.
3. **Annealed scale.**
   - Early outer iterations: broad structural proposals (large d, any s) and a low or zero
     structural token cost, so the zero-edit route doesn't dominate.
   - Later: shrink a trust region around each flight's incumbent or the archived stream motif,
     so structure settles and tactical edits handle sequencing.
   - Tie this to the existing λ/σ continuation and freeze everything before MM, so MM keeps a
     fixed objective.
4. **Price-guided proposals without templates.**
   - Add a best-response family: the cheapest path from entry to the base intercept on the
     current price grid (distance + w), simplified to ≤2 dogleg points.
   - Replace the fixed menus with parametric sampling over (s, d) and the tactical parameters.
   - Keep the motif archive (it only reuses accepted edits).
5. **Consistent baseline.** Measure delay against a flyable reference per flight (e.g. the
   fastest feasible route found at λ=0, cached and frozen before MM). Compare with ADS-B
   `transit_s` as a sanity check.
6. **Fix burst infeasibility at the root cause.** Find out why waves fail: candidate coverage,
   the arrival-time window, prescreen cuts, beam width, wake spacing under compression. Fix
   that rather than loosening limits.

## Objectives / acceptance (KDFW 18R bench; record each run under the monitor)

- **Flyable base:** ≥95% of zero-edit base routes are flyable from every entry stream (first
  40 waves).
- **Burst coverage:** most bench waves are feasible, including bursts. Report incomplete /
  infeasible waves and off-chart interventions separately from fuel and delay (plan §3.2).
- **Emergence, measured not eyeballed:**
  - routes change across exploration iterations;
  - MM accepts updates over several iterations and stays monotone;
  - occupancy concentrates (fewer occupied cells, more mass in the top cells);
  - same-stream tracks converge (pairwise track distance falls);
  - Phase 2 extracts few branches per entry with high support.
- **Ablation:** λ=0 vs λ>0 shows the trail effect (more concentration with λ>0).
- **Tests:** the suite passes. Rewrite tests that encoded the old geometry, and say which ones
  and why.

## Constraints

- Follow `AGENTS.md`:
  - feature map in `docs/src` mirroring `src/mountaincarve`;
  - experiment batches in `output/YYYY-MM-DD_HHMM_<name>/` with a README catalog and one md per
    experiment;
  - run through `uv` with `. .\scripts\env.ps1`;
  - never vendor strangetide.
- Run experiments with `RunRecorder` (`scripts/run_phase1_monitored.py` or `observer=`), so
  the dashboard can verify them.
- Keep changes incremental and measurable. After each step, compare against the 1240 and 1741
  smoke batches.
