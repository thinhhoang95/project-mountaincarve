# mountaincarve

Emergent TMA arrival procedure design. A two-phase bilevel pipeline:

1. **Phase 1**: trail-formation Majorization-Minimization of a concave airspace-usage
   penalty over a bank of stochastic arrival waves. Each wave is solved by a chart-neutral
   beam sequencer (`SPEED` / `VECTOR` / `ARC` + stabilized FAF join).
2. **Phase 2**: transition-preserving extraction of a `TF`/`RF` chart, a chart-bound
   sequencer, and an optional derivative-free geometry polish.

Trajectories are verified with [strangetide](https://github.com/thinhhoang95/project-strangetide),
a C++20 4D trajectory simulator exposed via nanobind.

Design: [docs/plans/1128_elaborted_implementation_for_tma_design.md](docs/plans/1128_elaborted_implementation_for_tma_design.md)
(from [1128_Automated_Procedure_Design.md](docs/plans/1128_Automated_Procedure_Design.md)).
Feature map: [docs/src/README.md](docs/src/README.md).

## Environment setup (Windows)

The uv env `mountaincarve` lives on C: (`%USERPROFILE%\.venvs\mountaincarve`, same drive as
the uv cache, so installs hardlink). D: is exFAT, which has no junctions or symlinks, so the
repo has no `.venv`. Instead, dot-source `scripts/env.ps1` in each new shell: it sets
`UV_PROJECT_ENVIRONMENT` for that session only (so `uv sync` / `uv run` target the C: env),
creates the env if missing, and activates it.

```powershell
. .\scripts\env.ps1
uv sync --all-extras
```

Without it, `uv sync` would create a fresh `.venv` on D:. VS Code picks the interpreter and
terminal env var up from `.vscode/settings.json`. Python is pinned to 3.13 because the
strangetide extension is built as `cp313`.

## Environment setup (macOS)

Same idea on macOS: the repo sits on an exFAT volume, so the env lives on the internal disk
(`~/.venvs/mountaincarve`). Source `scripts/env.sh` in each new shell (sets
`UV_PROJECT_ENVIRONMENT`, creates the env if missing, activates it), then build and link
strangetide in one step:

```bash
source scripts/env.sh
uv sync --all-extras
scripts/build_strangetide_macos.sh
```

The build script uses the `macos-release` preset but puts the build tree in
`~/.cache/strangetide/macos-release` (exFAT's AppleDouble `._*` files break CMake's
FetchContent extraction under `../project-strangetide/build`), takes cmake/ninja/nanobind
from a separate `~/.venvs/strangetide-build` env, and finishes with `link_strangetide.py --dir`.
The Windows steps below are unchanged.

## Linking strangetide

strangetide is a CMake project, not a wheel. Build its Python binding, then point this
env at the staged package with a `.pth` file (a rebuild is picked up with no reinstall):

```powershell
# in D:\project-strangetide (Strawberry gcc toolchain, as used for build/gcc-release)
cmake -S . -B build/gcc-release -G Ninja -DCMAKE_CXX_COMPILER=g++ -DCMAKE_BUILD_TYPE=Release -DSTRANGETIDE_BUILD_PYTHON=ON
cmake --build build/gcc-release
```

```powershell
# back in D:\project-mountaincarve
uv run python scripts/link_strangetide.py            # --preset <dir> or --dir <path> to choose a build
```

`STRANGETIDE_SOURCE_DIR` / `STRANGETIDE_PYTHON_DIR` override the defaults
(`../project-strangetide`, `build/gcc-release/python`).

## ADS-B data (OpenSky)

`mountaincarve-adsb` downloads historical ADS-B state vectors around an airport (default
KDFW) from the OpenSky Network's Trino database. It then derives the **arrival demand**: one
row per landing with entry point, entry time, runway and landing time. It uses the Python
`trino` client, so no Java CLI is needed.

You need an OpenSky account with Trino access. Credentials are found automatically in this
order:
1. The `OPENSKY_USERNAME` / `OPENSKY_PASSWORD` environment variables.
2. The file named by `$OPENSKY_CONF`.
3. `opensky.conf` in the current directory, then in the repository root.

The usual setup is an `opensky.conf` in the repo root. It is gitignored, so never force-add it:

```ini
[opensky]
username = <user>
password = <password>
```

```powershell
uv run mountaincarve-adsb download --start 2026-04-01                     # one KDFW local day
uv run mountaincarve-adsb download --start 2026-04-01 --end 2026-04-08    # a week (end exclusive)
uv run mountaincarve-adsb download --start 2026-04-01 --dry-run           # plan + SQL, no network
uv run mountaincarve-adsb demand   --start 2026-04-01 --entry-radius-nm 40   # recompute offline
uv run mountaincarve-adsb status   --start 2026-04-01
```

Naive times are airport-local (`--tz` overrides). Re-running is incremental: hours already
on disk with the same query parameters are skipped. Useful options: `--radius-nm` (download
box, default 60), `--sample-s` (default 10 s per aircraft), `--ceiling-ft` (default 30000),
`--entry-radius-nm` (default 50), `--force`, `--data-dir`. One hour takes about 30 s. The query
follows the [OpenSky Trino guide](https://openskynetwork.github.io/opensky-api/trino.html).
Contact OpenSky before bulk downloads of a week or more.

Data lives under `data/` (gitignored; `$MOUNTAINCARVE_DATA_DIR` overrides). Every partition is UTC:

```
data/adsb/KDFW/
  states/2026-04-01/2026-04-01T05.parquet   raw state vectors, one file per UTC hour
  demand/2026-04-01.parquet                 one row per arrival landing that UTC day
```

```python
from pathlib import Path
from mountaincarve.adsb.demand import load_demand
from mountaincarve.adsb.store import AdsbStore
demand = load_demand(AdsbStore(Path("data"), "KDFW"), t0_utc, t1_utc)
```

Column definitions, provenance metadata and the detection rules are in
[docs/src/adsb/README.md](docs/src/adsb/README.md).

## Monitoring dashboard

Pass a `RunRecorder` as the Phase 1 observer and open the dashboard in another shell. It shows
the grid occupancy and prices, trajectories, cell-transition topology, the extracted chart, the
plan per wave, convergence, the hyperparameter schedule and sanity checks, live while the run goes.

```powershell
uv run python scripts/run_phase1_monitored.py --extract       # monitored Phase 1 + Phase 2 extraction
uv run python -m mountaincarve.monitor --root output         # http://127.0.0.1:8765/
```

```python
from mountaincarve.monitor import RunRecorder
with RunRecorder(out_dir / "monitor" / "phase1", sim=sim) as rec:
    res = run_phase1(waves, env, sim, observer=rec)
    rec.log_chart(extract_chart(res, env, sim), "extracted")
```

Details: [docs/src/monitor/README.md](docs/src/monitor/README.md).

## Multi-entry and multi-runway scaling (KDFW)

`mountaincarve` supports multiple simultaneous landing runways and all four corner-post
entry streams (`NW`, `SW`, `NE`, `SE`) in a single shared TMA Cartesian frame via
`RunwaySpec` (`env.py`) and `make_kdfw_env(runways=...)` /
`build_multi_runway_waves_from_adsb(...)` (`adsb/waves.py`). This enables gradual scaling
from single-runway 4-entry (`18R`), to one-direction parallel runways (`18R`+`17C`,
`18R`+`17C`+`17L`, optional diagonal `13R`), and then opposite-direction North flow
(`36L`+`35C`, `36L`+`35C`+`35R`).

> **KDFW-specific assumptions vs. airport-agnostic core:**
> The optimization core (`env.py`, `inner/`, `outer/`, `chart/`) is airport-agnostic: it operates
> on arbitrary `RunwaySpec` geometries, keep-out polygons, and `FafGate` bounds. The items below
> are **KDFW-specific** (clearly marked in `adsb/waves.py` and `scripts/run_scaling_experiments.py`)
> and should be adapted when extending the framework to other airports:
>
> | Setting | KDFW Value | Why KDFW-specific / How to Port |
> | :--- | :--- | :--- |
> | `independent_parallel_sep_nm` | `0.71` NM (4,300 ft) | FAA JO 7110.65 §5-9-7 simultaneous independent parallel approaches for KDFW's spaced parallels (`18R`/`17C` at 1.45 NM, `17C`/`17L` at 0.82 NM, reciprocals `36L`/`35C`/`35R`). Waives 3 NM horizontal sep *only* once both aircraft are established on distinct parallel finals; 3 NM / 1,000 ft holds everywhere earlier (incl. turn-on), and FAF wake spacing/CPS remain per runway. Defaults to `None` (disabled) on generic `TmaEnvironment`; disable via `independent_parallel_sep_nm=None`. |
> | Corner-post streams (`_assign_stream`) | 4 quadrants (`NW`, `SW`, `NE`, `SE`) | Models KDFW TRACON's four corner posts. Other airports should define airport-specific entry fixes or bearing clusters. |
> | `entry_capture_nm` | `10.0` NM (`KDFW_QUADRANT_ENTRY_CAPTURE_NM`) | Broad 90° quadrant streams span 11–30 NM along KDFW's 38 NM ring (p90 spread 2.5–8.6 NM from median). Airports with tight point-fix STAR entries should keep the generic `6.0` NM default. |
> | Departure keep-outs | Inner parallels `18L`/`17R` (South) or `36R`/`35L` (North) | Reflects KDFW's inner-departure / outer-arrival parallel layout. Crossing or offset departure corridors at other airports need custom polygons. |
> | `FafGate` & grid bounds | 2,400–3,800 ft MSL, `[-56, +56]` NM | Matches KDFW's 607 ft field elevation and 38 NM entry ring. Adjust for higher-elevation or larger/smaller TMAs. |

## Test

```powershell
uv run pytest
uv run ruff check
```

Tests marked `strangetide` are skipped when the extension is not linked. The ADS-B suite
(`adsb` marker, offline, no credentials needed) is optional and deselected by default:

```powershell
uv run pytest -m adsb        # only the ADS-B suite
uv run pytest -m '""'        # everything
```

## Layout

- `src/mountaincarve/`: `grid` (3D FAF-frame cells, arc-length occupancy), `penalty`
  (concave penalty, MM weights, acceptance), `inner/` (sequencer), `outer/` (Phase 1),
  `chart/` (Phase 2), `adsb/` (OpenSky download + arrival demand), `_strangetide` (import bridge)
- `data/`: downloaded data, gitignored (layout in [docs/src/adsb/README.md](docs/src/adsb/README.md))
- `scripts/`: `link_strangetide.py`, `env.ps1` / `env.sh` (Windows / macOS env), `build_strangetide_macos.sh`
- `tests/`: pytest suite
- `docs/`: plans and the feature map
- `output/`: timestamped experiment batches (see `AGENTS.md`)
