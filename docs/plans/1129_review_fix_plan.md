# Fix plan for Critical/High review findings (2026-11-29)

Sources: Codex review (`docs/reviews/2026-11-29_codex_tma_design_impl_review.md`, IDs `C01..`, `H01..`)
and Gemini review (IDs `G-C1..`, `G-H1..`). Only findings rated Critical or High by at least one
reviewer are in scope. Medium/Low/Nit findings are out of scope unless listed here.

Baseline: commit `940cc7b`, `uv run --no-sync pytest -q` → 25 passed.

## 1. Deduplicated issue list

| # | Issue | Codex | Gemini | Owner |
|---|---|---|---|---|
| 1 | FAF gate: heading tolerance never checked; stabilized length has 0.35 NM slack and no monotone-progress check | C01 | G-H4.1-2 | A |
| 2 | 4D separation only checked at 2 s samples; rollout output sampled at 10 s | C02 | (M9) | A (check), B (sampling) |
| 3 | Keep-out test only uses samples + midpoints | C03 | (M4) | A |
| 4 | Wake minima taken from FAF order for the whole flight (wrong while overtaking) | (L02) | G-C1 | A |
| 5 | 1.0 s silent FAF spacing slack; FAF-spacing failure recorded as a fake 4D conflict and skips the 4D check | (L02) | G-H4.3 | A |
| 6 | Vertex masking creates phantom segments in `wave_occupancy` / `count_coaltitude_crossings` | (M07) | G-H5 | A |
| 7 | `P_cross` missing from beam ranking and 1-opt; 1-opt can raise true `J_ops` | (M03) | G-H3 | A (helper), D, I |
| 8 | CPS constrains placement order but not realized FAF order; 1-opt can reorder; returned order is stale | H01 | (M5) | D |
| 9 | `allow_earlier_than_slot=False` blocks 1-opt improvements and speed-ups of uncontested flights | – | G-H2 | D, E |
| 10 | Stage 1 pre-screen false rejections (SW flight: 17 truly feasible, 0 feasible survivors); calibration uses different options from production | (M05) | G-C3.4 | E |
| 11 | Exploratory VECTOR/ARC/2-token candidates starved once the motif archive warms up | – | G-H1 | CK |
| 12 | `Speed.t_start` ignored; token activation semantics differ from grammar | H07 | (M1) | B |
| 13 | Initial heading depends on the candidate route when `entry_heading_deg` is None | H08 | – | B |
| 14 | MM runs on the feasible subset only; unresolved waves dropped after one tolled retry; monotone flag vacuous; "25x penalty" is the empty-grid constant | H02 | G-C3.3 | F |
| 15 | Motif score ignores cost weights/tokens; multi-use motifs never evicted; archive mutated mid-batch | (M10) | G-H7 | F |
| 16 | Chart extraction ignores `rho` and the transition graph; 2D mean polylines; forced outlier merge; no altitude profile | H03 | G-C2 | G |
| 17 | Replay-gated pruning deletes a branch with zero successful baseline replays (`+0.0%`) | H05 | G-H8 | G |
| 18 | Chart geometry limits not enforced on compiled legs (`R_min` at 220 kt, min-leg, JOIN angle, no validator) | H06 | G-H10 | G (fit), H (validator) |
| 19 | "Chart-only" does not hold: per-flight entry substitution, no intermediate node turn-in, distance mode cuts RF arcs and skips the intercept | H04 | G-H9 | I |
| 20 | Polish compares different wave sets, breaks RF geometry, no constraint checks, hard-coded beam width | (M14) | G-H11 | J |
| 21 | `summarize_policy` silently drops paired waves; no `n_scored`; flags trusted | (M15) | G-H6 | CK |
| 22 | M1 free vs regularized runs use different search budgets | H09 | G-C3.2 | L |
| 23 | Shifted-grid run changes five settings at once | H10 | (M13) | L |
| 24 | Zero burst waves in the paired table; no extraction-failure diagnostic | (M16) | G-C3.1, G-H12 | L |
| 25 | Feature map / docstrings overstate conformance | (N01) | (Low) | M |

## 2. Decisions taken (flag if you disagree)

1. **Stabilized final** is judged on the flown ground track: a continuous segment ending at the
   FAF crossing with `|y| <= final_xtrack_tol_nm`, track angle within `final_heading_tol_deg` of
   the inbound course (+x), strictly increasing `x`, and along-track length
   `>= min_stabilized_nm - stabilized_len_tol_nm` (new field, default 0.1 NM). Route compilers add
   a JOIN lead margin so rollouts meet this.
2. **FAF time spacing** has no hidden slack: `FAF_SPACING_TOL_S = 1e-6`.
3. **Upstream wake direction** is decided per time interval by who is physically ahead
   (smaller remaining path distance to the FAF), not by final FAF order.
4. **Boundary contact with a keep-out counts as a violation.**
5. **Speed tokens**: implement station-based activation if Strangetide per-leg speed windows
   allow it; otherwise reject `Speed.t_start != 0` explicitly. Lateral tokens whose `t_start`
   has already passed start when the previous token completes (documented reschedule).
6. **MM bank**: retry unsolved waves at zero toll and with a widened search before freezing;
   if some still fail, the result is labelled a *subset* result with explicit IDs.
   `lam_final` is not retuned: the reported "penalty" gains a `penalty_excess` column
   (penalty minus the empty-grid constant), which is the number comparable with `J_ops`.
7. **Chart entry**: a flight may use a branch chart-only when its entry point is within
   `entry_capture_nm` of the charted IF; it then flies direct to the first charted fix. This
   connector is recorded in the lever audit.

## 3. Shared contracts between agents

`env.py` (owner A) will export:

```python
FAF_SPACING_TOL_S: float = 1e-6

@dataclass(frozen=True)
class FafGate:           # existing fields kept
    stabilized_len_tol_nm: float = 0.1

@dataclass(frozen=True)
class FeasibilityReport:  # existing fields kept
    faf_spacing_violations: tuple[tuple[str, str, float, float], ...] = ()  # (a, b, dt_faf_s, min_t_s)

def stabilized_final_length_nm(traj: Trajectory4D, gate: FafGate) -> float: ...
def count_crossings_against(
    traj: Trajectory4D, others: Sequence[Trajectory4D], *,
    vertical_thresh_ft: float = DEFAULT_VERTICAL_SEP_FT, exclude_final_nm: float = 4.5,
) -> int: ...   # number of `others` that `traj` crosses co-altitude; summing over sequential
                # placements equals count_coaltitude_crossings(all)
def pair_min_horiz_sep_nm(...)  # internal; dynamic leader rule
```

Existing public signatures in `env.py` stay call-compatible.

`inner/prescreen.py` (owner E):

```python
def prescreen_candidates(flight, chains, nom_info, t_slot_s, env, weights=None, *,
                         eta_tol_s: float = 25.0,
                         t_floor_s: float | None = None,          # hard separation floor; None = no floor
                         allow_earlier_than_slot: bool | None = None)  # deprecated alias, kept working
```

`chart/extract.py` (owner G): `ChartBranch.alt_profile_ft: tuple[float, ...] | None = None`
(altitude at each node), `PROTO_JOIN_LEAD_NM` constant, `ProcedureChart.validation: tuple[str, ...] = ()`.

`chart/validate.py` (owner H, new file):

```python
@dataclass(frozen=True)
class ChartViolation: branch_id: str; kind: str; detail: str
def validate_branch(branch, env, *, max_cas_kt=280.0, min_leg_nm=2.5, min_final_nm=None) -> list[ChartViolation]
def validate_chart(chart, env, **kw) -> list[ChartViolation]   # includes cross-branch crossing-altitude check
```

## 4. Waves and file ownership

No two agents in the same wave edit the same file. Agents never commit.

- **Wave 1**: A `env.py` · B `inner/simulator.py`, `inner/grammar.py` · CK `inner/candidates.py`,
  `metrics.py` · F `outer/*.py` · G `chart/extract.py` · H `chart/validate.py` (new)
- **Wave 2** (needs A, B): D `inner/sequencer.py` · E `inner/prescreen.py` ·
  I `chart/sequencer.py` · J `chart/polish.py` (+ wires `validate_chart` into `extract_chart`)
- **Wave 3**: L `scripts/run_m1_kdfw_experiment.py`, `tests/test_pipeline_kdfw.py`, re-run batch ·
  M `docs/src/**`, package docstrings

Each agent adds its own new test file under `tests/` and runs only that file while others work.
The full suite is run by the coordinator between waves.
