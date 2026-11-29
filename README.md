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
- `scripts/`: `link_strangetide.py`
- `tests/`: pytest suite
- `docs/`: plans and the feature map
- `output/`: timestamped experiment batches (see `AGENTS.md`)
