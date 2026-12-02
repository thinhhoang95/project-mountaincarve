# KDFW specifics in mountaincarve

Every place where the code assumes Dallas/Fort Worth International (KDFW), its runway
layout or its traffic, and what to change to move to another TMA. Snapshot of the working
tree on 2026-12-01 (`main` @ 15cc16a plus uncommitted changes).

Each item is tagged with how it is bound into the code:

- **HARD**: hard-coded KDFW fact or name. It must be replaced for a new airport.
- **TUNED**: a generic mechanism whose default value was chosen for KDFW geometry or
  KDFW ADS-B data. It works elsewhere but the value must be re-derived.
- **FAA**: a US/FAA rule. It holds for any US airport but not under ICAO-only rules.
- **LATENT**: an assumption that is correct at KDFW only by coincidence of its layout.
  It breaks silently elsewhere (or in a KDFW configuration not yet exercised).

Paths below are relative to the repository root.

---

## 1. Summary

| # | Topic | Where | KDFW value | Tag |
| :-- | :--- | :--- | :--- | :-- |
| 1 | Airport record (ARP, elevation, timezone, 14 runway ends) | `adsb/airports.py` `KDFW`, `AIRPORTS` | 32.8968 N, 97.0380 W, 607 ft, `America/Chicago` | HARD |
| 2 | FAF placed 5 NM before threshold on the extended centerline | `frame.py` `DEFAULT_FAF_DIST_NM` | 5.0 NM | TUNED |
| 3 | Environment factories named and built for KDFW | `adsb/waves.py` `make_kdfw_env`, `make_kdfw_18r_env` | `KDFW` hard-wired | HARD |
| 4 | FAF gate altitudes / speeds | `make_kdfw_env`, `make_kdfw_18r_env` (`FafGate` default differs) | 2,400-3,800 ft MSL, 150-210 kt | TUNED |
| 5 | Departure keep-out polygons | `make_kdfw_env`, `make_kdfw_18r_env` | boxes past 18L/17R (36R/35L) thresholds; east-side block for 18R | HARD |
| 6 | South/North flow decided from reference heading | `make_kdfw_env` `south_flow` | `90 <= hdg <= 270` | LATENT |
| 7 | Entry streams = 4 corner-post quadrants (NW/SW/NE/SE) | `adsb/waves.py` `_assign_stream`, `ALL_CORNER_STREAMS` | cardinal split of ARP bearing | HARD / LATENT |
| 8 | 18R "two-stream" bench (NW + SW only) | `build_waves_from_adsb(allowed_streams=("NW","SW"))`, M1 scripts | west-side arrivals to west runway | HARD |
| 9 | Entry ring, projection radius, altitude and speed clipping | `adsb/demand.py` `DemandParams`, `adsb/waves.py` builders | 50 NM ring, projected to 38 NM, 9-15 kft, 220-275 kt | TUNED |
| 10 | Default wave wind | `adsb/waves.py` builders | 200 deg / 12 kt | LATENT |
| 11 | Burst threshold and burst compression | `adsb/waves.py`, `select_benchmark_waves`, M1 script | 95 s mean gap; x0.72 (x0.75 in script) | TUNED |
| 12 | Simultaneous independent parallel finals (3 NM waiver once established) | `env.py` `independent_parallel_sep_nm`, `are_independent_parallels`, `check_pair_separation_wake`; enabled by `make_kdfw_env` | >= 0.71 NM (4,300 ft) centerline spacing | FAA / HARD (opt-in) |
| 13 | Wake time spacing and radar minima tables | `env.py` `DEFAULT_WAKE_*` | L/M/H, 3/4/5/6 NM, 80-150 s | FAA |
| 14 | Synthetic wake mix | `adsb/waves.py` `_deterministic_wake` | 10% L / 75% M / 15% H | TUNED |
| 15 | Final-approach "box" half-width 1.0 NM, length gate+0.5/+1.0 NM | `env.py`, `chart/extract.py`, `chart/validate.py`, `outer/phase1.py`, `metrics.py` | fixed 1.0 NM | LATENT |
| 16 | Hand-designed chart geometry (downwind vs direct feeder) | `chart/sequencer.py` `build_hand_designed_merge_chart` | SW = downwind, NW = direct; 10/14/4.5/2.5 NM offsets | TUNED |
| 17 | Chart entry capture radius | `ChartSequencerConfig.entry_capture_nm`, M1 script | 6 NM default, 9 NM in experiments (NW scatter 8.7 NM) | TUNED |
| 18 | "Typical minimum entry altitude" in altitude deconfliction | `chart/extract.py:1681` | 9,000 ft | TUNED |
| 19 | ADS-B download defaults | `adsb/cli.py`, `adsb/states.py` | `--airport KDFW`, 60 NM box, 30,000 ft ceiling | HARD / TUNED |
| 20 | Grid extents and altitude bands | `make_kdfw_env`, `make_kdfw_18r_env` | +-56 NM square; 18R: x -60..40, y -60..20; bands 1/10/25 kft | TUNED |
| 21 | Scripts, data paths, catalog, wave-id regex, tests | `scripts/*.py`, `tests/*.py` | `data/adsb/KDFW`, `18R`, `NW`/`SW` | HARD |

Details follow.

---

## 2. Airport reference data — `src/mountaincarve/adsb/airports.py`

- **HARD** `_KDFW_PAIRS` (`airports.py:60`): the 7 runways as threshold pairs
  `13L/31R`, `13R/31L`, `17L/35R`, `17C/35C`, `17R/35L`, `18L/36R`, `18R/36L`. Source is the
  FAA runway table in project-rustlingtree (`data/kdfw_procs/kdfw-runways.txt`).
  **Displaced thresholds are ignored**: the threshold is the pavement end.
- Runway course is the **true** bearing between the two thresholds (`_runway_pair`). 18R
  comes out at ~180.2 deg true. The `make_kdfw_18r_env` docstring says "~176 deg", which is
  closer to the magnetic course. The code never uses magnetic values.
- **HARD** `KDFW = Airport(...)` (`airports.py:70`): ARP 32.896828 / -97.037997, elevation
  607 ft, timezone `America/Chicago`. `AIRPORTS` holds only KDFW. `get_airport` raises for
  anything else.
- The timezone matters: CLI times are airport-local, and one local day spans two UTC demand
  files (UTC-5/-6). The M1 script hard-codes this as "day D and D+1"
  (`scripts/run_m1_kdfw_experiment.py:217`, `curated_demand_files`). That only works west of
  UTC.

**To port:** add an `Airport` with its runway pairs (from the national runway table, decide
on displaced thresholds) and register it in `AIRPORTS`.

## 3. Coordinate frame — `src/mountaincarve/frame.py`

- The frame is generic (origin at the FAF, `+x` along the landing course, `+y` left).
- **TUNED** `DEFAULT_FAF_DIST_NM = 5.0` (`frame.py:27`): the FAF is put 5 NM before the
  threshold on the extended centerline. The published FAF/FAP is not used. For a new airport,
  read the published FAF distance per runway, or check that 5 NM is acceptable.
- In multi-runway environments the shared frame is the FAF frame of `runways[0]`. Every other
  runway is a `RunwaySpec` (FAF offset + course) in that frame (`waves.py:134-153`).

## 4. Environment factories — `src/mountaincarve/adsb/waves.py`

Both factories are KDFW-only (they call `FafFrame.from_airport(KDFW, ...)`). Nothing outside
them builds a `TmaEnvironment` from real data, so a new airport needs a new factory (or a
generic factory fed by a config record, see §12).

### 4.1 `make_kdfw_env(runways=("18R",), ...)` (`waves.py:85`) — multi-runway, 4 corner posts

- Supported configurations (docstring): South flow `18R`, `18R+17C`, `18R+17C+17L`
  (+ diagonal `13R`). North flow `36L+35C`, `36L+35C+35R` (+ `31R`).
- **TUNED** FAF gate (`waves.py:127`): `alt 2,400-3,800 ft MSL`, `CAS 150-210 kt`,
  `min_stabilized_nm 4.0`. It is shared by all runways. The `FafGate` dataclass default
  (`env.py:159`) is different (2,500-3,500 ft, 150-205 kt). The altitudes are **MSL**, so
  they implicitly include KDFW's 607 ft elevation. Re-derive them from field elevation and
  the published FAF crossing altitude.
- **TUNED** grid (`waves.py:155`): symmetric `[-56, +56] x [-56, +56]` NM about the reference
  FAF, so that four corner posts projected to 38 NM fit with room to manoeuvre.
- **HARD** keep-outs (`waves.py:162-184`): one "inner departure climb" box past the
  thresholds of the **inner departure parallels 18L/17R** (South) or **36R/35L** (North),
  `x 4.5..24 NM`, up to 12,000 ft. It encodes KDFW's operating split: the outer
  runways (18R/17C/17L, 36L/35C/35R) take arrivals and 18L/17R take departures.
- **LATENT** South/North detection: `south_flow = 90 <= runway_heading_deg <= 270`
  (`waves.py:166`). It only makes sense for an airport whose main runways run N-S.
- **LATENT** the keep-out's lateral band is asymmetric (`y -4..+6` South, `y -6..+4` North).
  It assumes `runways[0]` is the **west-most** arrival runway (18R or 36L), so the departure
  runways lie on the `+y` side (South) or `-y` side (North). With `runways=("17C", ...)`
  first, the box would be in the wrong place.
- **HARD + FAA** if `len(runways) > 1`, `independent_parallel_sep_nm` is set to
  `FAA_INDEPENDENT_PARALLEL_SEP_NM = 0.71` by default (§7).
- Env name `KDFW_<rwys>_all_entries`.

### 4.2 `make_kdfw_18r_env(...)` (`waves.py:206`) — the 18R "two-stream" bench

- Used by every M0/M1 experiment script and by most tests.
- **TUNED** asymmetric grid `x -60..+40`, `y -60..+20` NM (west-heavy: only NW and SW
  entries).
- **HARD** keep-outs:
  - `east_parallel_departures`: `x -35..15`, `y 7..35` NM, up to **18,000 ft**. It blocks
    the whole east side (17C/17L traffic and east departures). An NE/SE entry cannot
    reach 18R in this environment.
  - `south_departure_climb`: `x 3.5..22`, `y -5..7`, up to 12,000 ft.
- Docstring geometry: NW corner post around `(-40, -30)`, SW around `(+20..+30, -40)`.
- Same gate as §4.1. Single runway, so no `RunwaySpec` list. Env name `KDFW_18R_two_stream`.

## 5. Entry streams (corner posts) and wave construction — `src/mountaincarve/adsb/waves.py`

### 5.1 Stream naming

- **HARD** `_assign_stream(bearing_deg)` (`waves.py:44`): the stream is the **quadrant of
  the entry bearing from the ARP**: `[0,90) NE`, `[90,180) SE`, `[180,270) SW`,
  `[270,360) NW`. `ALL_CORNER_STREAMS = ("NW", "SW", "NE", "SE")` (`waves.py:80`).
- This follows KDFW's four-corner-post arrival structure: the inbound flows sit near the
  diagonals, far from the cardinal cut lines.
- **LATENT** at an airport whose arrival flows come in near N/E/S/W, a cardinal cut splits
  one flow into two streams. The bearings also come from the **ARP** (`demand.py:223`), not
  the FAF.
- **Every downstream layer keys on these names**: `ArrivalFlight.entry_fix`,
  `env.stream_key` (`"NW"` single runway, `"NW_18R"` multi-runway), chart branches
  (`NW_B0`, `NW_NOM`, `NW_EXT`), the motif archive, pruning budgets
  (`max_branches_per_stream`) and reports. The names are just strings, so a new airport may
  use its own (e.g. real arrival-gate names) once a different assignment function exists.

### 5.2 Which streams are used

- **HARD** `build_waves_from_adsb(..., allowed_streams=("NW", "SW"))` (`waves.py:390`): the
  single-runway builder defaults to the KDFW 18R two-stream bench.
- **HARD** `scripts/run_m1_kdfw_experiment.py:246` keeps only waves whose stream set is
  exactly `{"NW", "SW"}`. `:557` picks two NW and two SW contention cases. The report text
  mentions NW/SW throughout.
- `build_multi_runway_waves_from_adsb` (`waves.py:269`) defaults to all four streams and can
  require `min_active_runways` / `min_active_streams`.

### 5.3 Entry state from ADS-B

| Item | Where | Value | Note |
| :--- | :--- | :--- | :--- |
| Entry ring | `DemandParams.entry_radius_nm` (`demand.py:72`) | 50 NM about the ARP | last inbound crossing |
| Projection | `entry_radius_scale_nm` (`waves.py:282`, `:395`) | 38 NM | radial rescale about the **reference FAF** (origin), not the ARP; keeps bearing and timing, makes rollouts uniform |
| Entry altitude | `np.clip(raw_alt, 9_000, 15_000)`, missing -> 12,000 ft (`waves.py:336`, `:448`) | 9-15 kft | KDFW arrivals; the projected 38 NM point keeps the 50 NM altitude |
| Entry CAS | GS x sqrt(sigma), clipped 220-275 kt, missing GS -> 320 kt (`waves.py:338`, `:450`) | 220-275 kt | wind ignored in GS->CAS |
| Entry heading | `None` (simulator points it along the nominal route's first leg) | — | ADS-B heading not used |
| Runway | landing runway actually observed (multi-runway builder only) | — | single-runway builder leaves `runway=""` |
| Aircraft type | `"synthetic"` | — | ADS-B type not used |
| Wake class | `_deterministic_wake(icao24)` hash, ~10% L / 75% M / 15% H (`waves.py:56`) | — | not from data; a KDFW-like mix |

### 5.4 Wind, wave kind, burst compression

- **LATENT** default wind `WindSpec(from_deg=200, speed_kt=12)` (`waves.py:364`, `:473`).
  This is a **headwind for South flow**, but a ~12 kt **tailwind** for the North-flow
  configurations that `make_kdfw_env` advertises (36L/35C/35R). Pass `wind=` explicitly for
  North flow or any other airport. (`WindSpec`'s own default is 270/10, `env.py:184`.)
- **TUNED** wave kind: `burst` if the mean entry gap (per runway in the multi-runway builder)
  is `< 95 s` (`waves.py:359`, `:468`).
- **TUNED** `select_benchmark_waves(compress_burst_factor=0.72)` (`waves.py:490`): the
  docstring states the reason. KDFW 18R arrivals are already metered before the 50 NM ring
  (natural gaps ~90-120 s), so the densest windows are time-compressed to create delay
  pressure. The M1 script uses `COMPRESS_BURST = 0.75`. Re-check against the new airport's
  natural gaps.

## 6. ADS-B download and demand extraction — `src/mountaincarve/adsb/`

The method is generic (geometry only, no flight catalog), but the defaults were tuned and
validated on KDFW.

- **HARD** `--airport` defaults to `KDFW` (`cli.py:31`).
- **TUNED** download box `--radius-nm 60` (`cli.py:47`) and altitude ceiling
  `30,000 ft` (`states.py:78`, comment: "KDFW arrivals cross 50 NM at <= ~24,000 ft").
  Check the ceiling against the new airport's arrival profiles at the entry ring.
- **TUNED** `DemandParams` (`demand.py:71`): `final_len_m 15,000`, `xtrack_max_m 300`,
  `heading_tol_deg 20`, `final_ceiling_ft 4,500` above field, `go_around_s 1,800`.
  - With `xtrack_max_m = 300`, a point is assigned to the **nearest** centerline. At KDFW,
    17C and 17R are only ~365 m apart (`tests/test_adsb.py:166`), and the 17C and 13L
    thresholds are ~500 m apart (the rustlingtree classifier confuses them,
    `docs/src/adsb/README.md`). Close parallels and crossing thresholds elsewhere need the
    same check.
  - The method was validated against rustlingtree's KDFW 2026-04-01 day (1,008 vs 1,019
    arrivals, landing times within 7 s median).
- Data layout `data/adsb/<ICAO>/` is generic.
- **HARD** the demand bank (`output/2026-11-29_1053_kdfw_seasonal_demand/`) is KDFW: 12
  Wednesdays, local days in America/Chicago. It notes the KDFW flow mix (mostly South;
  2026-01-14 North; 2026-02-18 mixed) and the autumn-2025 FAA flight-reduction exclusion.

## 7. Separation rules — `src/mountaincarve/env.py`

### 7.1 Simultaneous independent parallel finals (the horizontal-separation waiver)

- **FAA + HARD (opt-in)** `FAA_INDEPENDENT_PARALLEL_SEP_NM = 0.71` (4,300 ft, FAA JO
  7110.65 §5-9-7) and `PARALLEL_COURSE_TOL_DEG = 1.0` (`env.py:197-198`).
- `TmaEnvironment.independent_parallel_sep_nm` (`env.py:359`) defaults to `None` (rule off).
  `make_kdfw_env` turns it on whenever more than one runway is active (§4.1).
- Qualification, `are_independent_parallels` (`env.py:405`): distinct runways, courses
  within 1 deg, and the perpendicular distance from runway A's centerline to runway B's FAF
  at least the threshold. At KDFW, 18R/17C = 1.45 NM, 17C/17L = 0.82 NM and 18R/17L qualify.
  18R/18L (0.20 NM) and the diagonal 13R (~41 deg off) do not
  (`tests/test_multi_runway.py:111-134`).
- Waiver, `check_pair_separation_wake` (`env.py:743`): horizontal separation is dropped for
  `t >= max(t_est_a, t_est_b)`, the time **both** aircraft are established on their own
  final. `_established_on_final_time_s` (`env.py:520`) uses the same corridor test as the
  stabilized-final gate (`|ly| <= final_xtrack_tol_nm = 0.5`, track within
  `final_heading_tol_deg = 15` of the course, monotone progress). Before that, including the
  turn-on, the full 3 NM (or wake) / 1,000 ft rule applies.
- What it does **not** model: no NTZ/monitoring and no dependent approaches with a diagonal
  stagger. Pairs that do not qualify fall back to full radar separation. FAF wake time spacing (and the CPS rank bound in
  `inner/sequencer.py:119`) is applied **per runway** only, via `same_runway`.
- **To port:** decide whether the new airport runs independent, dependent or no parallel
  approaches and under which rulebook (FAA vs ICAO PANS-ATM Mode 1/2/3). Set or replace
  `independent_parallel_sep_nm` accordingly. A different threshold or a dependent stagger
  needs new code.

### 7.2 Minima tables

- **FAA** `DEFAULT_WAKE_TIME_SEP_S` and `DEFAULT_WAKE_HORIZ_SEP_NM` (`env.py:25-48`):
  legacy L/M/H classes, radar minima 3/4/5/6 NM, FAF time spacing 80-150 s ("prototype
  values ... at ~160-175 kt approach speed"). `DEFAULT_VERTICAL_SEP_FT = 1,000`. These are
  generic US terminal assumptions, not KDFW, but a non-US port (RECAT-EU, ICAO 5 NM TMA
  minima, time-based separation) must replace them.

## 8. Final-approach geometry constants

These are written as generic constants but were sized for KDFW's runway spacing and the
4 NM stabilized-final gate.

- `FafGate` tolerances (`env.py:159`): `min_stabilized_nm 4.0`, `final_xtrack_tol_nm 0.5`,
  `final_heading_tol_deg 15`, `faf_capture_radius_nm 0.75`. They are also the
  "established" test of §7.1.
- Edit grammar (`inner/grammar.py:29-37`): `JOIN_MIN_DIST_NM 4.0`, intercept angles
  `{20, 30}` deg, `MAX_OFFSET_NM 25` (dogleg offset, sized for a 38 NM entry radius),
  vector legs 2-15 NM.
- **LATENT** the "final box" excluded from crossing counts, upstream occupancy and density
  scoring is `lx >= -(min_stabilized + 0.5 or + 1.0)` and a **fixed half-width of 1.0 NM**:
  `env.py:965`, `chart/extract.py:642`, `chart/extract.py:1639`, `chart/validate.py:307`,
  `outer/phase1.py:173`. With 17C/17L only 0.82 NM apart, one runway's box contains the
  other runway's final. At an airport with closer parallels the width should come from
  runway spacing (or the gate's `final_xtrack_tol_nm`).
- **LATENT** several call sites read the **global** `env.faf_gate` instead of the
  per-runway gate (`inner/sequencer.py:107`, `chart/sequencer.py:411`, `metrics.py:153`,
  `chart/extract.py:835`, `chart/extract.py:1799`). Correct only because `make_kdfw_env` gives every runway the same
  gate.

## 9. Chart layer — `src/mountaincarve/chart/`

### 9.1 Hand-designed baseline chart (`chart/sequencer.py:699`)

`build_hand_designed_merge_chart` is the human reference design. It is parameterized by the
median entry point of each stream, but its shapes were drawn for KDFW 18R:

- The stream type is decided by the median local `x` of its entries.
  - `mx > -s_fin` (the entry is abeam or beyond the final, e.g. **SW** for 18R) -> a
    **downwind** stream: IF -> downwind fix `(-s_fin-10, +-14)` -> base/intercept
    `(-s_fin-4.5, +-2.5)` -> JOIN at `-s_fin` -> FAF. The extended version uses
    `(-s_fin-18, +-17)`, `(-s_fin-10.5, +-2.5)` and a JOIN 6 NM further out.
  - Otherwise (upstream of the final, e.g. **NW** for 18R) -> a **direct** 30 deg merge plus
    one bypass dogleg (`HAND_BYPASS_OFFSET_NM = 8`, at most 0.3 of the chord) that joins
    6 NM further out. It flips to the FAF side if the away side hits a keep-out.
- `s_fin = max(6.0, min_stabilized + 1.0)` (`:717`). The side is the sign of the median
  local `y`.
- All distances are absolute NM sized for a 38 NM entry radius and a 4-6 NM final. A TMA
  with a different radius, an offset final or a different downwind spacing needs new
  numbers or a new baseline.

### 9.2 Extraction, validation, chart sequencing

- **TUNED** `ChartSequencerConfig.entry_capture_nm = 6.0` (`chart/sequencer.py:73`). The
  M1 experiments use **9.0** because the KDFW NW entry scatter reaches 8.7 NM (SW 5.5 NM)
  (`scripts/run_m1_kdfw_experiment.py:82`). With 6.0 one NW flight is uncovered. Re-measure
  the per-stream entry scatter at a new airport.
- **TUNED** `deconflict_crossing_altitudes` (`chart/extract.py:1681`): when raising the
  higher branch would put it above **9,000 ft**, "typical minimum entry altitude", the lower
  branch is pushed down instead. 9,000 ft equals the entry-altitude clip floor of §5.3.
  Both must change together.
- **TUNED** chart CAS options `200-280 kt` (`chart/sequencer.py:60`), `max_cas_kt 280` and
  `rf_alt_ft 8,000` for RF radius sizing (`chart/extract.py:311`, `chart/validate.py:127`),
  RF altitude clip 3,000-11,000 ft (`chart/extract.py:529`), and `PROTO_MIN_LEG_NM 2.5`,
  `PROTO_MIN_FINAL_NM 4.0`, `PROTO_MAX_INTERCEPT_DEG 30` (`chart/extract.py:44-47`). They
  are placeholders (US-style speeds below 10,000 ft) rather than KDFW procedure data.
- Clustering (`cluster_tol_nm 4.5`, `max_branches_per_stream 4`, `rdp_eps_nm 1.8`) is
  generic, but the budget of 4 branches per stream was tuned on the NW/SW bench.

## 10. Simulator assumptions — `src/mountaincarve/inner/simulator.py`

Not KDFW-specific, but tuned at KDFW scale. Check them when the TMA size, field elevation or
climate changes.

- Strangetide base scenario `data/scenarios/partial_descent.json` (`:466`): one aircraft
  performance model for every flight (aircraft type is `"synthetic"`).
- Weather: ISA, `1013.25 hPa`, a two-layer wind (surface and 18,000 ft, upper = 1.4 x
  surface speed by default) (`:478-494`). No temperature deviation, so hot Texas summers are
  not modelled.
- Descent CAS clipped to 185-295 kt (`:345`, `:551`). The ground-speed clock is `CAS x 1.12`
  (`:346`, also `inner/candidates.py:142`, `inner/sequencer.py:171`), a fixed TAS factor for
  roughly 5-10 kft. Cruise pressure altitude is `max(entry_alt, 10,000 ft)` (`:553`).
- `MAX_BANK_DEG = 25` (`:51`). Nominal timing probes at 195/250/290 kt (`:706`). Scheduling
  horizon `t_nom + 450 s` (`:738`).

## 11. Scripts, tests, outputs

- **HARD** `scripts/run_m1_kdfw_experiment.py`: `make_kdfw_18r_env`, `KDFW`, runway `"18R"`,
  `data/adsb/KDFW/demand`, `CATALOG_REL` (the KDFW seasonal catalog), the wave-id regex
  `^(burst|nominal)_(\d+)_KDFW_18R_(w\d+)_` (`:135`), output folder `*_kdfw_18r_m0_m1`, the
  NW/SW selection, and the report text.
- **HARD** `scripts/run_phase1_monitored.py` and `scripts/measure_route_shaping.py`:
  `make_kdfw_18r_env`, `KDFW`, `"18R"`, `data/adsb/KDFW/demand`.
- **HARD** tests: `make_kdfw_18r_env()` is the shared fixture of `test_chart_sequencer.py`
  and `test_inner_sequencer.py`. Entry coordinates such as `(-40, -30)` NW and `(25, -40)` SW
  are KDFW 18R corner posts. `test_multi_runway.py` checks the KDFW runway spacings.
  `test_adsb.py` uses KDFW runway geometry (17C/17R, 13R, 35L). They will keep passing, but
  they only prove the code at KDFW.
- `output/` batches are KDFW-only (every `*_kdfw_*` folder and the later ablations built on
  the 18R bench).
- The monitor is generic: it rotates the plot to north-up from
  `env.frame.runway_heading_deg`.

## 12. Porting checklist

What a new TMA needs, in order. Items 1-4 are the minimum to run Phase 1 on new data.

1. **Airport record**: add an `Airport` (ARP, elevation, IANA timezone, runway threshold
   pairs) to `adsb/airports.py`. Decide on displaced thresholds.
2. **ADS-B**: `mountaincarve-adsb download --airport XXXX ...`. Check the 60 NM box, the
   30,000 ft ceiling and `DemandParams` (entry ring radius, `xtrack_max_m` against the
   closest parallel spacing, final ceiling against field elevation). Fix the UTC/local day
   mapping if the airport is east of UTC.
3. **Entry streams**: replace `_assign_stream` with an airport-specific assignment
   (angular sectors around the real arrival gates, or clustering of entry bearings). Choose
   stream names. Pass `allowed_streams` explicitly.
4. **Environment factory**: write `make_<icao>_env` (or a generic `make_env(cfg)`), with:
   reference runway and FAF distance (published FAF if possible); `FafGate` (MSL altitudes
   from elevation and the published FAF crossing altitude; speed window); grid extents
   covering the projected entries; departure keep-outs from the airport's departure
   runways and SIDs; parallel-approach rule (§7.1); runway roles (arrival vs departure).
   Do not reuse the South/North heading test or the asymmetric keep-out band.
5. **Wave builder settings**: `entry_radius_scale_nm` (38), entry altitude clip
   (9-15 kft) and CAS clip (220-275 kt) from the new arrival profiles; wind (do not use the
   200/12 default); burst threshold (95 s) and compression factor from the natural gaps;
   a wake mix (or real types).
6. **Separation**: confirm or replace the FAA tables (§7.2).
7. **Chart layer**: re-measure per-stream entry scatter for `entry_capture_nm`. Revisit
   the 9,000 ft deconfliction floor, the hand-chart offsets, chart CAS options and the
   1.0 NM final-box half-width if parallels are closer than ~2 NM.
8. **Scripts/tests**: parameterize airport, runway and streams (CLI flags or a config
   file). Add a second-airport fixture so tests stop proving only KDFW.

A natural refactor is a single `TmaConfig` record (airport, runways and roles, FAF
distance, gate, keep-outs, stream sectors, entry projection and clips, default wind,
parallel rule, burst threshold, entry capture) loaded from a file. `make_kdfw_env` and
`make_kdfw_18r_env` would then become two KDFW config instances, and the scripts would take
a config path instead of importing KDFW symbols.

---
In extract.py:L1450-1775

No KDFW-specific **logic or runway/stream assumptions** were added — the core fixes (global vertical monotonicity, `280 ft/NM` + `1.5 NM` deceleration buffer, per-crossing skip keys, remaining-distance over/under ordering, coordinated splits, and probe/replay gating) are all generic jet-physics and graph algorithms.

However, being completely honest, **three numeric defaults** in [extract.py](file:///Volumes/CrucialX/project-mountaincarve/src/mountaincarve/chart/extract.py) are currently tuned to KDFW's arrival envelope (same **TUNED / LATENT** category as in [docs/kdfw_specifics.md](file:///Volumes/CrucialX/project-mountaincarve/docs/kdfw_specifics.md)):

| Constant | Where | Current default | Why it's KDFW-tuned |
| :--- | :--- | :--- | :--- |
| `max_alt_min_ft` | [extract.py:1464](file:///Volumes/CrucialX/project-mountaincarve/src/mountaincarve/chart/extract.py#L1464), [1700](file:///Volumes/CrucialX/project-mountaincarve/src/mountaincarve/chart/extract.py#L1700) | `8,500 ft` | Chosen as 500 ft below KDFW's `9,000 ft` entry-altitude clip floor. At a high-elevation airport (e.g., Denver at 5,434 ft MSL, entries ~14–20 kft) it would unnecessarily cap floors too low; at a 6,000 ft TMA it would be too high. |
| `min_entry_alt_ft` / `max_entry_alt_ft` | [extract.py:1610-1611](file:///Volumes/CrucialX/project-mountaincarve/src/mountaincarve/chart/extract.py#L1610-L1611) | `9,000` / `15,000 ft` | Matches KDFW's `[9,000, 15,000] ft` wave clip rather than auto-deriving `(min, max)` entry altitude from `waves` when `waves` is provided. |
| Fallback probe wind | [extract.py:1622](file:///Volumes/CrucialX/project-mountaincarve/src/mountaincarve/chart/extract.py#L1622) | `200° / 12 kt` | KDFW South-flow default — **only** used when `waves` is `None`/empty (when `waves` is passed, it uses `waves[0].wind`, so North flow or any other airport's wind is picked up automatically). |

*(The `240 kt` check below `10,050 ft` on line 1631 is the standard FAA/ICAO 250 kt / 10,000 ft MSL rule, not KDFW-specific.)*

If you want to make `deconflict_crossing_altitudes` completely self-calibrating for any airport, it's a tiny change to derive `min_entry_alt_ft`, `max_entry_alt_ft`, and default `max_alt_min_ft = min_entry_alt_ft - 500` directly from `waves` whenever `waves` is passed (and fall back to `0 kt` calm wind when `waves` is omitted).