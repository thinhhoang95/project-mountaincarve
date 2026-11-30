# Gemini Emergence Diagnosis & Implementation Objectives

**Date:** 2026-11-29  
**Scope:** Read-only code and evidence diagnosis of `D:\project-mountaincarve` (building on uncommitted `main` changes in `src/mountaincarve/inner/simulator.py`) and read-only inspection of `D:\project-strangetide`, against the brief `docs/plans/1129_emergent_route_shaping_brief.md` and prior review `docs/reviews/2026-11-29_codex_tma_design_impl_review.md`.

**Baseline evidence inspected:**
- `output/2026-11-29_1240_phase1_monitor_smoke/` (old downwind/base default: 3/4 waves in MM cohort, `w023` excluded, MM updates = 0, 7 branches)
- `output/2026-11-29_1741_direct_intercept_default/` (direct-to-INTC default: 2/4 waves in MM cohort, `w023` + `w038` excluded, MM updates = 1 then 0, 4 branches)
- Baseline `pytest -q`: `220 passed, 2 failed, 14 deselected` (`tests/test_pipeline_kdfw.py::test_kdfw_m0_and_full_two_phase_pipeline` and `tests/test_prescreen.py::test_calibration_eta_error_and_no_total_miss[SW]`)

---

## Part 1: Ranked Root-Cause Diagnosis

### Problem A: Why the default route from SW entries is unflyable

| Rank | Root Cause | File:Line Evidence | Certainty |
| :---: | :--- | :--- | :---: |
| **A1** | **Hardcoded `INTC` at `d_int = 4.5 NM` forces a 115–126° fly-over turn and 51% radius shrinkage, breaking Strangetide's 1 NM `route.corridor`.** Removing the old downwind/base waypoint left `ENTRY -> INTC(4.5 NM before JOIN) -> JOIN -> FAF`. From SW (`x ∈ [26.5, 31.9], y ∈ [-27.2, -20.6]`), the corner at `INTC` is `114.6°–125.6°` (median `122.2°` at 30° join; `132°–135°` at 20°). Turns `> 120°` exceed `opt.max_flyby_turn_deg` and convert to fly-over transitions; simultaneously, transitions at `INTC` and `JOIN` do not fit inside the `4.5 NM` leg, so Strangetide scales both turn radii down to `51%` (floor `35%`). At ~245–275 kt the aircraft swings `0.91 NM` past the `1.0 NM` `route.corridor` hard limit (`62/102` SW flights fail at 30°; `102/102` at 20°). Every edited candidate also appends `cur -> INTC(4.5 NM) -> JOIN -> FAF`, causing **67/75 (89%) of SW candidates** on `w023`/`w038` to fail `route.corridor`. | `src/mountaincarve/inner/simulator.py:159-165, 285-296`; `D:\project-strangetide\src\route.cpp:2014-2035, 2102-2130` | **100% (Verified)** |
| **A2** | **Failed nominal rollouts poison `t_nom_s`, FCFS order, and `nominal_profile`.** `get_wave_nominals` accepts any finite `faf_time_s` even when `not strangetide_feasible`. On `w023`/`w038`, the infeasible SW fly-over loop finishes at `724.9 s` whereas the fastest feasible SW route arrives at `646.3 s` (+78.6 s error). Meanwhile `nominal_profile()` returns `None` whenever `not tr.strangetide_feasible`, falling back to a crude constant-speed ETA estimate that causes `test_prescreen[SW]` to fail (`10.46 s` mean abs error > `10.0 s` limit). | `src/mountaincarve/inner/simulator.py:580-611`; `src/mountaincarve/inner/prescreen.py:86-126` | **100% (Verified)** |
| **A3** | *(Minor, data edge case)* **1/130 NW default failure is an ADS-B entry speed-limit violation, not geometry.** `KDFW_18R_w036_nominal` flight `ac77d3-1762987598` enters at `10,058 ft` and `275 kt`, triggering Strangetide `envelope.speed_limit` (`-25.0 kt` at `t=0.0`, 250 kt below 10,000 ft pressure altitude). | `src/mountaincarve/adsb/waves.py:201-203`; live `MarginRecord` check | **100% (Verified)** |

**Sanity check of physics-only fix:** Replacing `ENTRY -> INTC -> JOIN -> FAF` with the pure physics shortest straight-line + tangent-RF turn of radius `R >= R_min` onto `(-s_join, 0) -> (0, 0)` (zero entry-specific logic, zero templates) was verified read-only across all 232 flights of the first 40 KDFW 18R waves: **NW 129/130 (99.2%)** and **SW 102/102 (100.0%)** pass Strangetide, the FAF gate, and keep-outs.

---

### Problem B: Why burst waves stay infeasible (`"missing 6 flights"`)

| Rank | Root Cause | File:Line Evidence | Certainty |
| :---: | :--- | :--- | :---: |
| **B1** | **Candidate delay reachability is far below compressed-burst demand.** On `burst_00_KDFW_18R_w023_burst`, wake spacing (`H->M = 120 s`, `M->M = 85 s`) across 6 compressed flights requires delays of `+192.2 s` (rank 4, SW), `+188.4 s` (rank 5, NW), and `+258.1 s` (rank 6, SW) relative to `t_nom` (or `+271 s` and `+336 s` above true fast SW times). Yet `VECTOR_DIST_RANGE_NM = (2.0, 15.0)` and the fixed candidate menus produce a maximum feasible delay of only **`+195–202 s` on NW** and **`+108 s` on SW** even with `expanded=True, n_candidates=64`. Thus `w023` was infeasible even in `1240` (when SW defaults were flyable). | `src/mountaincarve/inner/grammar.py:34`; `src/mountaincarve/inner/candidates.py:86-162`; `output/2026-11-29_1240_phase1_monitor_smoke/exp01_phase1_monitored.md:10` | **100% (Verified)** |
| **B2** | **SW candidate collapse (8/75 feasible) + misranked FCFS order from failed `t_nom`.** Because 89% of SW candidates fail `route.corridor`, SW flights in `w023` and `w038` repeatedly hit Tier-3 terminal failure (`events.jsonl` lines 3–4). In addition, inflated SW `t_nom` (`724.9 s` vs true fast `646.3 s`) ranks SW `ace81d` at FCFS rank 4 behind Heavy `ab9d9e` (`713.8 s`) instead of rank 2, adding ~100 s of avoidable downstream delay. | `src/mountaincarve/inner/simulator.py:285-296, 602`; `src/mountaincarve/inner/sequencer.py:332`; `output/2026-11-29_1741_direct_intercept_default/monitor/phase1/events.jsonl:3-4` | **100% (Verified)** |
| **B3** | **Narrow greedy beam (`beam_width=2`) without incumbent protection + capped Tier-2 verification (`16`).** When `beam_width=2`, greedy `f_score` pruning can discard the only sequence that keeps later flights within reachability (in `1240`, `w038` failed all 4 explore iterations and `retry_1` at `beam_width=2`, and succeeded in `retry_2` at `beam_width=4`). Worse, in `1741` iter 5 MM, `nominal_01_w008` failed with `missing 6 flights` *despite* receiving a known-feasible `incumbent_chains`, because `incumbent_chains` is only injected into per-flight candidate lists and not preserved as a wave-level branch. Also, returning empty `{}` on beam collapse hides which step/flight failed behind `"missing 6 flights"`. | `src/mountaincarve/inner/sequencer.py:156-161, 283, 450-470`; `output/2026-11-29_1741_direct_intercept_default/monitor/phase1/events.jsonl` (iter 5 `w008`) | **95% (Verified)** |

---

### Problem C: Why routes barely change across outer iterations

| Rank | Root Cause | File:Line Evidence | Certainty |
| :---: | :--- | :--- | :---: |
| **C1** | **Critical bug: `outer/phase1.py` filters exploration incumbents by unpenalized `j_ops` alone, throwing away trail-forming solutions.** During `explore_B` (`λ > 0`), `solve_wave` minimizes `J_ops + <w_k, Δρ>`. Trail-aligned routes deliberately trade a small increase in `J_ops` for a larger drop in `<w_k, Δρ>`. Yet `outer/phase1.py:241` updates `best[wave_id]` only if `sol.j_ops < inc.j_ops`. Consequently, nearly all `explore_B` updates are rejected (`acc=False` in `1240` iters 2–3 and `1741` iters 1, 3), `incumbent_chains` keeps feeding back the `λ=0` route, and Stage 2 MM (`line 331`) re-initializes from the unformed `λ≈0` solutions. | `src/mountaincarve/outer/phase1.py:221-242, 330-331`; `output/2026-11-29_1240_phase1_monitor_smoke/monitor/phase1/events.jsonl`; `output/2026-11-29_1741_direct_intercept_default/monitor/phase1/events.jsonl` | **100% (Verified)** |
| **C2** | **No structural (coarse-scale) edits and no price-guided proposals.** `generate_candidates` does not accept `weights` (`w_k`) at all and samples blindly from small discrete tables. When `dt_req <= 20 s` (most uncontested flights), it only proposes small vectors `dists=(3, 5, 7) NM` and `angles=±20..45°`, incapable of reshaping a stream by 10–25 NM or steering into a low-price corridor. Every token is also anchored to the straight-to-INTC heading rather than an edited route. | `src/mountaincarve/inner/candidates.py:33-41, 100-162`; `src/mountaincarve/inner/simulator.py:165-168` | **100% (Verified)** |
| **C3** | **Early `explore_B` price savings are overwhelmed by `w_tok=15` and extra track-mile cost (`~21.5/NM`).** Extra path costs `~3.5 kg/NM` fuel + `~12 s/NM × 1.5 = 18.0/NM` delay ≈ `21.5 /NM`, plus `w_tok = 15.0` per token from iteration 0. Meanwhile at `iter 1 (λ=4, α=0.733, ε=0.35)`, flying in `ρ=1 NM/cell` vs empty space saves only `1.17 /NM` (`4.54 /NM` at `iter 2`). The zero-edit chain therefore wins by default until late exploration. | `src/mountaincarve/env.py:177-180`; `src/mountaincarve/outer/schedule.py:27-40, 79-83` | **95% (Verified)** |
| **C4** | **Prescreen 3D altitude mismatch distorts `<w_k, Δρ>` ranking.** `_analytic_xyz` linearly ramps altitude from entry to FAF, sitting `2,600–3,500 ft` below Strangetide's cruise-then-descend profile at midpoint (`3D_cell_jaccard = 0.57–0.69` vs `2D_cell_jaccard = 0.93–0.94`). Stage 1 therefore evaluates `grid_cost` in the wrong 2,000-ft altitude bands and can rank truly trail-aligned candidates below `top_k = 5`. | `src/mountaincarve/inner/prescreen.py:53-64, 181-194`; live 3D Jaccard check on `w014` & `w008` | **95% (Verified)** |

---

### Problem D: Why MM accepts 0–1 updates

| Rank | Root Cause | File:Line Evidence | Certainty |
| :---: | :--- | :--- | :---: |
| **D1** | **Un-smoothed `mm_sigma_nm = 0.0` creates razor-thin 2 NM trenches that blind random proposals cannot hit.** At `λ=12, α=0.5, ε=0.05, σ=0`, empty cells cost `26.83 /NM` while `ρ=1` cells cost `5.86 /NM`. Any partial move toward another track enters empty cells (`26.83 /NM`) and is rejected. Without price-guided shortest-path proposals or trust-region refinement around incumbents/motifs, random discrete vectors almost never align with exact occupied cells, so `n_updates == 0` triggers immediate termination on MM iter 0 (`outer/phase1.py:434`). | `src/mountaincarve/outer/phase1.py:345-435`; `src/mountaincarve/outer/schedule.py:41`; `src/mountaincarve/inner/candidates.py:33-41` | **100% (Verified)** |
| **D2** | **Broken MM initialization (`best` discards `explore_B` routes) + small cohort (`2–3` waves).** Because `best` retained `λ≈0` minimum-`J_ops` solutions (C1) and burst waves were excluded (B1–B2), MM begins cold on only 2–3 waves with thin density `ρ` and zero-edit incumbents. | `src/mountaincarve/outer/phase1.py:241, 328-338` | **100% (Verified)** |
| **D3** | **Incumbent loss inside `solve_wave` + prescreen 3D band mismatch (B3, C4).** In `1741` iter 5 MM, `w008` failed outright despite a feasible incumbent, and prescreen's linear-altitude `grid_cost` can filter out true MM-improving candidates before Stage 2 simulation. | `src/mountaincarve/inner/sequencer.py:156-161, 223-238`; `src/mountaincarve/inner/prescreen.py:53-64, 191` | **90% (Verified)** |

### Remaining built-in priors to remove (per brief)
1. Fixed `INTC` 4.5 NM before `JOIN` (`inner/simulator.py:159-165, 285-296`).
2. Initial heading, `VECTOR` angles, and token starts measured from the old default route (`inner/simulator.py:167-233, 408`).
3. Delay baseline measured against an unflyable default route (`env.py:858`, `inner/simulator.py:602`).
4. Hand-written candidate menus and 2-vector dogleg recipe (`inner/candidates.py:86-162`).
5. Fixed probe shape in `get_wave_nominals` (`inner/simulator.py:589-595`).
6. Synthetic intercept fix inserted by Phase 2 extraction (`chart/extract.py:321-336`).

---

## Part 2: Ordered Implementation Objectives for Stage 2

**Strict design rule (applies to every objective):** No shape templates, no entry-specific heuristics (`if entry_fix == "SW"`, `if x0 > ...`, hardcoded downwind/base/dogleg recipes), and no loosened tolerances or weakened tests. Only physics (`R_min(CAS, alt)`, descent capability), procedure rules (stabilized final `>= 4.0 NM`, intercept `<= 30°`, FAF gate, keep-outs, wake/radar separation), and generic geometry/optimization.

Every objective must be verified with:
- a monitored batch (`uv run --no-sync python scripts/run_phase1_monitored.py --extract ...`, saved under `output/YYYY-MM-DD_HHMM_<name>/` with `README.md` + per-experiment `.md` and separate reporting of infeasible/incomplete waves);
- the full test suite (`uv run --no-sync pytest -q`);
- updated feature maps in `docs/src/` for any modified modules;
- an explicit list of any rewritten tests and why.

---

### Objective 1: Physics-only flyable base route, consistent flyable reference, and 3D-accurate prescreen

**Scope:** `src/mountaincarve/inner/simulator.py`, `src/mountaincarve/inner/prescreen.py` (and `tests/` that encode the old `INTC` geometry).

**Requirements:**
1. **Dubins / tangent-RF base route (`inner/simulator.py`):** Replace `ENTRY -> INTC(4.5 NM) -> JOIN -> FAF` with the shortest turn-feasible path from any entry `(x0, y0)` onto the extended final `(-s_join, 0) -> (0, 0)` using only `R >= R_min(CAS, alt)` and the join rule (`s_join >= min_stabilized_nm`, intercept `<= intercept_deg`, tangent RF turn onto final; split RF arc if sweep `> 150°`; handle close-in edge cases cleanly). Use this same tangent-RF join after any edit sequence so edited routes never hit sharp fly-by kinks at `INTC`. No fixed `d_int = 4.5` corner and no entry-specific branches.
2. **Entry heading (`inner/simulator.py::entry_heading_deg`):** When `flight.entry_heading_deg is None`, derive the initial heading from the first leg of the physics-only base route (policy-independent: depends only on flight + env).
3. **Consistent flyable baseline (`inner/simulator.py::get_wave_nominals`):** Remove the hardcoded `slow_ch` probe shape (`Vector(30, ±60, 14)`). Never accept an infeasible rollout's `faf_time_s` as `t_nom_s` or `nominal_profile`; if the zero-edit base route is infeasible for a flight (e.g. too short to descend or entry edge case), fall back to the fastest feasible route found (and record `t_ref_s` cleanly so it can be cached and frozen before MM).
4. **3D-accurate prescreen altitude profile (`inner/prescreen.py`):** Extend `NominalProfile` to store simulated `z_ft` vs distance-to-go (not just `ttg_s`) and use it in `_analytic_xyz` (falling back to linear only when no flyable nominal exists).

**Passing criteria:**
- **Flyable base (all 40 KDFW 18R waves, 232 flights):** Checked via a verification command over `build_waves_from_adsb(..., max_waves=40, max_flights=6)` with zero-edit `EditChain()` at both `intercept_deg=30` and `intercept_deg=20`:
  - NW flyable (passes Strangetide + FAF gate + keep-outs): **≥ 95%** (expected `~99.2%`, 129/130).
  - SW flyable: **≥ 95%** (expected `~100%`, 102/102; baseline `1741` was `39.2%` at 30° and `0%` at 20°).
- **Prescreen calibration & 3D overlap:**
  - `uv run --no-sync pytest tests/test_prescreen.py -q` passes **100%** (including `[SW]` `mean_eta_abs_err_s < 10.0`, `abs(mean_eta_signed_err_s) < 6.0`, `best_feasible_in_topk is True`).
  - Analytic vs simulated 3D occupied-cell Jaccard on `w014` and `w008` nominal trajectories: **≥ 0.85** (baseline was `0.57–0.69`).
- **Smoke batch:** `uv run --no-sync python scripts/run_phase1_monitored.py --name obj1_flyable_base --explore-iters 4 --mm-iters 4 --extract` runs cleanly and writes complete batch artifacts.
- **Code check:** No hardcoded `d_int = 4.5`, no downwind/base coordinates, and no `entry_fix` / `x0 > ...` entry-specific branches in `inner/simulator.py`.

---

### Objective 2: Two-scale edit grammar (structural doglegs + tactical tokens) and burst-wave feasibility

**Scope:** `src/mountaincarve/inner/grammar.py`, `src/mountaincarve/inner/simulator.py`, `src/mountaincarve/inner/candidates.py`, `src/mountaincarve/inner/sequencer.py`, `src/mountaincarve/monitor/serialize.py`.

**Requirements:**
1. **Structural dogleg tokens (`inner/grammar.py`, `inner/simulator.py`):** Add a structural waypoint / dogleg edit parameterized relative to the flight's base route: 1–2 lateral waypoints `(s, d)` where `s ∈ (0, 1)` is along-track fraction along the base route and `d ∈ [-25, +25] NM` is signed lateral offset perpendicular to the base route chord/tangent. Compile structural waypoints with turn-feasible RF fillets (radius `>= R_min`) and finish with the Objective 1 tangent-RF join onto `(-s_join, 0) -> (0, 0)`.
2. **Two-scale composition:** Allow structural dogleg(s) + tactical tokens (`Speed`, `Vector`, `Arc`) in `EditChain`. Measure every tactical `Vector`/`Arc` heading and start relative to the **edited (post-dogleg) route**, never the unedited default. Distinguish structural vs tactical token counts cleanly so exploration can anneal structural token cost without breaking `J_ops` in MM.
3. **Parametric candidate generation (`inner/candidates.py`):** Replace the hand-written discrete menus and hardcoded 2-vector recipe (`candidates.py:86-162`) with parametric sampling over `(s, d)` + tactical parameters + motif archive reuse. Derive the target detour offset `|d|` geometrically from `dt_req_s` (`extra_nm ≈ dt_req_s * gs_nm_s`) so burst flights requiring `150–350 s` of delay receive geometrically reachable `(s, d)` proposals on both sides (zero shape templates).
4. **Sequencer burst-wave fixes (`inner/sequencer.py`):**
   - Protect `incumbent_chains`: if a known-feasible `incumbent_chains` is supplied to `solve_wave`, never let greedy beam pruning lose wave feasibility (preserve/evaluate the incumbent solution as a fallback candidate if beam search fails or scores worse on the wave objective).
   - Ensure Tier-2 widening deduplicates properly and has enough budget to explore large-delay `(s, d)` proposals without being starved by early-cut rejects.
   - Surface the failing flight/step in `FeasibilityReport.reasons` / `WideningEvent` when beam search collapses.
5. **Monitor serialization (`monitor/serialize.py`):** Render the new structural dogleg tokens cleanly in `chain_view`.

**Passing criteria:**
- **4-wave monitored smoke batch** (`uv run --no-sync python scripts/run_phase1_monitored.py --name obj2_burst_coverage --n-nominal 2 --n-burst 2 --explore-iters 4 --mm-iters 4 --extract`):
  - **4/4 waves feasible (`mm_status == "full_bank"`, 0 excluded waves)** — both `burst_00_KDFW_18R_w023_burst` and `burst_01_KDFW_18R_w038_burst` are solved feasibly (baseline `1240`: 3/4; `1741`: 2/4).
  - `mm_objective_monotone is True`.
- **Broader 8-wave burst stress check** (`--n-nominal 4 --n-burst 4 --explore-iters 2 --mm-iters 2`):
  - **≥ 7/8 (≥ 87.5%) total waves feasible**, including **≥ 3/4 (≥ 75%) burst waves feasible**; any incomplete wave reported separately.
- **Full test suite:** `uv run --no-sync pytest -q` passes **100%** (0 failures, including `test_pipeline_kdfw` and `test_prescreen`).

---

### Objective 3: Price-guided best-response proposals, annealed two-scale exploration, and fixed Phase 1 / MM convergence

**Scope:** `src/mountaincarve/inner/candidates.py` (or new `inner/price_path.py`), `src/mountaincarve/inner/sequencer.py`, `src/mountaincarve/outer/schedule.py`, `src/mountaincarve/outer/phase1.py`.

**Requirements:**
1. **Fix `outer/phase1.py` exploration incumbent & MM handoff:**
   - Stop discarding `explore_B` solutions via `sol.j_ops < inc.j_ops` (`outer/phase1.py:241`). Track the active trail-formed solution per wave across exploration (accepting feasible updates that improve the current penalized surrogate `J_ops + <w_k, Δρ>` or updating the active exploration state cleanly), pass the active exploration chains as incumbents to the next exploration iteration, and initialize Stage 2 MM from the converged end-of-exploration feasible solutions (keeping a fallback map of last-known feasible solutions per wave so no previously feasible wave is lost before MM).
   - Freeze each flight's flyable delay reference (`t_ref_s`, e.g., fastest feasible route found by the end of `explore_A` at `λ=0`, sanity-checked against ADS-B `transit_s`) **before Stage 2 MM** so MM operates on a strictly fixed objective.
2. **Price-guided best-response candidate family (`inner/candidates.py` / `inner/price_path.py`):**
   - Given the current price grid `w_k`, compute shortest-cost paths from `(entry_x, entry_y)` to the base intercept on the 2D horizontal grid with edge cost `step_len * (c_dist + w_k(z_est(s), y, x))` (using the flight's altitude profile `z_est` and blocking keep-out cells), and simplify each path to **1–2 structural `(s, d)` dogleg waypoints**!
   - Produce a small family of price-guided proposals (e.g., 2–4 distance/price trade-off scales or delay-adjusted variants) in both `explore_B` AND Stage 2 MM so flights can jump directly into occupied 2 NM corridors even when `mm_sigma_nm = 0.0`.
3. **Annealed scale & structural token cost (`outer/schedule.py`, `outer/phase1.py`, `inner/candidates.py`):**
   - Early exploration (`explore_A` + early `explore_B`): broad structural sampling (`|d|` up to 25 NM, full `s ∈ (0.15, 0.85)`) and low/zero structural token cost (`w_tok_struct` annealed from `0.0` up to its fixed final value before MM) so zero-edit routes do not choke off structure formation.
   - Late exploration & MM: shrink a trust region around each flight's incumbent `(s, d)` and archived stream motifs (while retaining price-guided proposals), with all objective parameters (`λ, α, ε, σ, w_tok_struct, t_ref`) **strictly frozen** before MM iter 0.

**Passing criteria:**
- **6-wave monitored emergence batch** (`uv run --no-sync python scripts/run_phase1_monitored.py --name obj3_emergence --n-nominal 3 --n-burst 3 --explore-iters 6 --mm-iters 6 --lam-final 12.0 --extract`):
  - **Feasibility:** ≥ 5/6 waves in MM cohort (target 6/6, `full_bank`), infeasible waves reported separately.
  - **Exploration movement:** mean `rel_rho_change` over `explore_B` iterations **> 0.05**, and **≥ 30%** of flights in the cohort change routes across exploration.
  - **Multi-iteration monotone MM:** MM accepts **≥ 3 total wave updates across ≥ 2 distinct MM iterations** (baseline `1240`: 0 updates; `1741`: 1 update), `mm_objective_monotone is True`, and `mm_objectives[0] - mm_objectives[-1] > 1.0`.
  - **Concentration from iter 0 (`λ=0`) to final MM:**
    - Upstream effective cells (`1/HHI`, excluding final `min_stabilized_nm + 0.5`) drops by **≥ 10%**;
    - Upstream occupied cells count drops, and top-20% cell occupancy mass share increases;
    - Mean within-stream pairwise lateral track distance drops on both NW and SW from iter 0 to final MM.
- **Full test suite:** `uv run --no-sync pytest -q` passes **100%**.

---

### Objective 4: Phase 2 extraction cleanup (remove synthetic intercept-fix prior)

**Scope:** `src/mountaincarve/chart/extract.py` (and `chart/validate.py` if needed).

**Requirements:**
1. Remove the hardcoded intercept-fix insertion loop (`chart/extract.py:321-336`) in `_polyline_to_chart_nodes`.
2. Replace it with physics-only smooth tangent-RF final join onto `(-s_join, 0) -> (0, 0)` consistent with Objective 1 (`s_join >= min_stabilized_nm`, `R >= R_min(max_cas_kt)`, `intercept <= 30°`), preserving observed transition support and `validate_chart` checks.

**Passing criteria:**
- On the 6-wave monitored batch (`--n-nominal 3 --n-burst 3 --explore-iters 6 --mm-iters 6 --lam-final 12.0 --extract`):
  - Phase 2 extracts **≤ 3 branches per entry stream** (NW and SW), with **top branch support ≥ 50%** of its stream's flights (baseline `1240`: 7 branches with four 1-flight branches; `1741`: 4 branches with three 1-flight branches).
  - Extracted chart serves feasible waves chart-only (`n_off_chart_interventions == 0`) in replay without geometry validation failures on the final join.
- `chart/extract.py` contains no synthetic `intc` waypoint insertion heuristic.
- `uv run --no-sync pytest -q` passes **100%**.

---

### Objective 5: Matched `λ = 0` vs `λ > 0` ablation, `docs/src` feature maps, and artifact audit

**Scope:** Ablation runner/script, `output/YYYY-MM-DD_HHMM_<name>/`, `docs/src/**`, `tests/**`.

**Requirements:**
1. Run a **strictly matched ablation** (`λ_final = 0.0` vs `λ_final = 12.0`) on the **same 6+ KDFW 18R waves** (e.g. 3 nominal + 3 burst), same seed, same `explore_iters` / `mm_iters`, same `SequencerConfig` (`beam_width`, `n_candidates`, `top_k`, `run_1opt`), both recorded via `RunRecorder` so both can be inspected in the dashboard.
2. Write the ablation report in a timestamped `output/YYYY-MM-DD_HHMM_lambda_ablation/` batch with `README.md` + per-experiment `.md`, reporting separately:
   - complete vs incomplete/infeasible waves and off-chart counts (plan §3.2);
   - paired fuel, mean/p90/max delay (plus ADS-B `transit_s` sanity comparison);
   - upstream occupied cells, upstream effective cells (`1/HHI`), top-20% cell mass fraction;
   - within-stream pairwise lateral track distance (NW, SW);
   - Phase 2 extracted branch count and branch support distribution.
3. Update `docs/src/` feature maps (`inner/README.md`, `outer/README.md`, `chart/README.md`, `monitor/README.md`, and root `docs/src/README.md` if needed) to accurately reflect every changed module.
4. Confirm every test rewritten across Objectives 1–5 is documented with its reason (old geometry encoded vs new physics contract).

**Passing criteria:**
- **Trail effect proven in matched ablation (`λ > 0` vs `λ = 0` on paired feasible cohort):**
  - `λ > 0` achieves **≥ 10% lower upstream effective cells (`1/HHI`)** than `λ = 0`;
  - `λ > 0` achieves **strictly fewer upstream occupied cells** than `λ = 0`;
  - `λ > 0` achieves **strictly lower mean within-stream pairwise track distance** than `λ = 0`;
  - `λ > 0` yields **fewer or equal Phase 2 branches with higher top-branch support** than `λ = 0`.
- **All tests pass:** `uv run --no-sync pytest -q` exits `0` (`0 failed`).
- **All `AGENTS.md` rules satisfied:** feature maps in `docs/src/`, timestamped output batches with `README.md` + per-experiment `.md` + separate infeasible reporting, no vendoring of `strangetide`, no git commit/push/stash/reset/branch switches.
