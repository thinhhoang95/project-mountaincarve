#!/usr/bin/env bash
# Build strangetide's Python binding on macOS and link it into the mountaincarve env.
#
#     source scripts/env.sh && scripts/build_strangetide_macos.sh
#
# The build tree goes on the local disk (~/.cache/strangetide/macos-release), not under
# ../project-strangetide/build: on exFAT, macOS writes AppleDouble `._*` files next to
# FetchContent's extracted archives, which stops CMake from flattening them and breaks
# the configure step. cmake/ninja/nanobind come from a separate build-tool env so
# `uv sync` (which removes untracked packages) never touches them.
set -euo pipefail

repo="$(cd "$(dirname "$0")/.." && pwd)"
src="${STRANGETIDE_SOURCE_DIR:-$repo/../project-strangetide}"
out="${STRANGETIDE_BUILD_DIR:-$HOME/.cache/strangetide/macos-release}"
tools="${STRANGETIDE_TOOLS_VENV:-$HOME/.venvs/strangetide-build}"
py="${UV_PROJECT_ENVIRONMENT:-$HOME/.venvs/mountaincarve}/bin/python"

[ -x "$py" ] || { echo "error: no env at $py; run 'source scripts/env.sh' first" >&2; exit 1; }
if [ ! -x "$tools/bin/cmake" ]; then
    uv venv "$tools" --python 3.13
    uv pip install --python "$tools/bin/python" cmake ninja nanobind==3.1.0
fi
export PATH="$tools/bin:$PATH"

cmake -S "$src" --preset macos-release -B "$out" \
    -DSTRANGETIDE_BUILD_PYTHON=ON -DSTRANGETIDE_BUILD_TESTS=OFF \
    -DPython_EXECUTABLE="$py" \
    -Dnanobind_DIR="$("$tools/bin/python" -m nanobind --cmake_dir)"
cmake --build "$out"
"$py" "$repo/scripts/link_strangetide.py" --dir "$out/python"
