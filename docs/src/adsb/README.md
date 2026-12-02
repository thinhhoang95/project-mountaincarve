# Feature map: `src/mountaincarve/adsb`

OpenSky ADS-B download around an airport (default KDFW) and arrival-demand extraction.
CLI: `uv run mountaincarve-adsb download|demand|status` (also `python -m mountaincarve.adsb`).

| Module | Status | Contents |
| :--- | :--- | :--- |
| `airports.py` | **done** | `Airport`, `RunwayEnd` (threshold + true course), `KDFW` (7 runways / 14 ends), `get_airport` |
| `timewindow.py` | **done** | CLI time parsing (naive = airport-local), half-open UTC window, UTC hour/day enumeration (DST-safe) |
| `opensky.py` | **done** | `Credentials.discover` (env `OPENSKY_USERNAME`/`OPENSKY_PASSWORD`, then `$OPENSKY_CONF`, then `opensky.conf` in cwd, then repo root; INI `[opensky]` section; password never in `repr`), `TokenProvider` (Keycloak JWT, refresh before expiry), `OpenSkyTrino` (Python `trino` client, retry + backoff), `QueryRunner` protocol |
| `states.py` | **done** | `StatesRequest` (box around airport, `sample_s`, `ceiling_ft`, `max_pos_age_s`), `build_states_query` (one `state_vectors_data4` hour partition, plain filters only), `download_states` (skip hours already on disk with identical request; stop on auth failure) |
| `store.py` | **done** | `AdsbStore` paths, atomic parquet writes with JSON provenance in schema metadata, `read_meta` |
| `demand.py` | **done** | `DemandParams`, `extract_arrivals` (final-approach detection, go-arounds, landing time, entry crossing), `compute_demand_day`, `load_demand` |
| `waves.py` | **done** | `load_all_demand`, `make_kdfw_18r_env`, `make_kdfw_env` (symmetric 4-entry `[-56, +56]` NM grid, multi-runway `RunwaySpec`s for South or North flow, directional departure keep-out, opt-in KDFW `independent_parallel_sep_nm = 0.71` NM rule), `build_waves_from_adsb`, `build_multi_runway_waves_from_adsb`, `select_benchmark_waves` |
| `cli.py` | **done** | `download` (states, then demand), `demand` (recompute offline), `status`, `--dry-run` |

## Pipeline

1. **States** (network, `download`): one query per UTC hour, kept as simple as the
   [OpenSky Trino guide](https://openskynetwork.github.io/opensky-api/trino.html) asks
   (partition filter, plain predicates, no joins, windows or `ORDER BY`):
   ```sql
   SELECT time, icao24, trim(callsign), round(lat, 5), round(lon, 5),
          round(baroaltitude, 1), round(geoaltitude, 1), round(velocity, 1), round(heading, 1)
   FROM state_vectors_data4
   WHERE hour = <epoch hour>
     AND lat BETWEEN .. AND .. AND lon BETWEEN .. AND ..        -- --radius-nm box (60)
     AND onground = false
     AND time - lastcontact <= 15 AND time - lastposupdate <= 15 -- no stale vectors
     AND time % 10 = 0                                          -- --sample-s (10)
     AND coalesce(baroaltitude, geoaltitude, 0) <= 9144         -- --ceiling-ft (30000)
   ```
   State vectors are stored every second, so `time % N = 0` gives one sample per aircraft
   every N s. The server scans an hour in ~1–10 s of CPU. Wall time is mostly result transfer,
   so the defaults keep the payload small. On 2026-04-01 13Z this query returned 34 k rows in
   31 s. The first version (80 NM, 5 s, all columns, window-function thinning) returned
   106 k rows in 267 s. Both gave the same 88 arrivals and runways, with landing times a median
   of 1 s apart. The ceiling is safe for KDFW: arrivals cross 50 NM at ≤ 24,000 ft.
   Rows are sorted locally by (`icao24`, `time`). Hours that are not over yet are skipped.
   Failures are retried with backoff, and a failed hour is left missing for the next run.
   A rejected login stops the run. OpenSky allows 2 concurrent queries per user and asks for
   contact before bulk downloads of a week or more.
2. **Demand** (offline, runs after `download`, or on its own with `demand`): per UTC day,
   load that day's hours plus `--lookback-h` (2) hours before it, then for each aircraft:
   - drop ground rows (if present) and split the track at gaps > 10 min;
   - a point is on final for a runway end if it is 0–15 km before the threshold, within 300 m
     of the centerline, heading within 20° of the runway course, and below field + 4,500 ft.
     It takes the end with the smallest cross-track, which separates 17C and 17R (365 m apart);
   - consecutive on-final points form a pass (≥ 4 points spanning ≥ 2 km and moving
     toward the threshold). A pass followed within 30 min by a pass that starts further back
     counts as a go-around. The last pass is the landing;
   - landing time is `along = 0` from a line fit of time against along-track over the last 8 km;
   - entry is the last inbound crossing of the `--entry-radius-nm` (50) circle before landing,
     interpolated. If the track is first seen inside the circle, its first point is used and
     `entry_observed = False`.

No flight catalog (`flights_data4`) is needed. On rustlingtree's 2026-04-01 KDFW data
(60 s sampling), this finds 1,008 arrivals against rustlingtree's 1,019. Landing times
agree to a median of 7 s. Where the runways differ, the rustlingtree proximity
classifier labels 17C landings as 13L, whose threshold is ~500 m away.

## Data layout

All partitions are UTC. The default data root is `./data`; set `$MOUNTAINCARVE_DATA_DIR`
or pass `--data-dir` to change it. `data/` is gitignored.

```
data/adsb/<ICAO>/
  states/<YYYY-MM-DD>/<YYYY-MM-DD>T<HH>.parquet   raw state vectors, one file per UTC hour
  demand/<YYYY-MM-DD>.parquet                     arrivals whose landing time is in that UTC day
```

- Files are zstd parquet, written to `*.tmp` and then renamed. A file that exists is
  complete. An hour with no traffic is a zero-row file.
- Provenance is stored as JSON under schema-metadata key `mountaincarve`
  (`store.read_meta(path)`). States files record `request` (box, `sample_s`,
  `max_pos_age_s`, `ceiling_ft`, `schema_version`), `rows` and `downloaded_at`. An hour is re-downloaded only
  if its stored `request` differs from the current one, or with `--force`. Demand files record
  `params`, `arrivals`, `entry_unobserved`, `hours_used`, `hours_missing` and `computed_at`.
- A local day spans two UTC days (KDFW is UTC−5/−6). Use `demand.load_demand(store, t0, t1)`
  to get the arrivals in any window.

### `states` columns (OpenSky units; airborne rows only, `schema_version` 2)

| column | type | unit / meaning |
| :--- | :--- | :--- |
| `time` | int64 | epoch s (state time) |
| `icao24` | string | transponder address (hex) |
| `callsign` | string | stripped, may be null |
| `lat`, `lon` | float64 | deg WGS84, rounded to 1e-5 (~1 m) |
| `baroaltitude`, `geoaltitude` | float64 | m (barometric / GNSS) |
| `velocity` | float64 | ground speed, m/s |
| `heading` | float64 | true track, deg |

### `demand` columns (one row per arrival)

| column | type | meaning |
| :--- | :--- | :--- |
| `flight_id` | string | `<icao24>-<landing_time>` |
| `icao24`, `callsign` | string | callsign = most common non-empty in the segment |
| `runway` | string | landing runway end, e.g. `17C` (the requested runway in the demand) |
| `landing_time`, `landing_time_utc` | int64 / timestamp[s, UTC] | threshold crossing |
| `entry_time`, `entry_time_utc` | int64 / timestamp[s, UTC] | entry-circle crossing |
| `entry_lat`, `entry_lon` | float64 | deg |
| `entry_alt_ft` | float64 | baro (fallback GNSS), ft |
| `entry_bearing_deg` | float64 | true bearing of the entry point from the airport |
| `entry_dist_nm` | float64 | = entry radius when observed |
| `entry_gs_kt` | float64 | ground speed at entry |
| `entry_observed` | bool | False: track first seen inside the circle (partial track) |
| `transit_s` | int64 | `landing_time - entry_time` |
| `n_go_arounds` | int32 | missed approaches before this landing |
| `final_xtrack_m` | float64 | median cross-track on final (alignment quality) |

Report `entry_observed = False` rows separately from transit and delay statistics.
They are partial tracks.
