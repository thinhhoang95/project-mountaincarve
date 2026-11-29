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

## Test

```powershell
uv run pytest
uv run ruff check
```

Tests marked `strangetide` are skipped when the extension is not linked.

## Layout

- `src/mountaincarve/`: `grid` (3D FAF-frame cells, arc-length occupancy), `penalty`
  (concave penalty, MM weights, acceptance), `inner/` (sequencer), `outer/` (Phase 1),
  `chart/` (Phase 2), `_strangetide` (import bridge)
- `scripts/`: `link_strangetide.py`
- `tests/`: pytest suite
- `docs/`: plans and the feature map
- `output/`: timestamped experiment batches (see `AGENTS.md`)
