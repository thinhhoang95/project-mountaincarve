# Source from the repo root to use the mountaincarve uv env on the local disk (macOS/Linux):
#
#     source scripts/env.sh
#
# The repo lives on an exFAT volume, so the env is kept on the internal disk
# (~/.venvs/mountaincarve) for speed, mirroring scripts/env.ps1 on Windows. This sets
# UV_PROJECT_ENVIRONMENT for the current shell only, so `uv sync` / `uv run` target it,
# creates the env if missing, and activates it. Override with MOUNTAINCARVE_VENV.

venv="${MOUNTAINCARVE_VENV:-$HOME/.venvs/mountaincarve}"
export UV_PROJECT_ENVIRONMENT="$venv"

if [ ! -x "$venv/bin/python" ]; then
    mkdir -p "$(dirname "$venv")"
    uv venv "$venv" --python 3.13 --prompt mountaincarve
fi
. "$venv/bin/activate"
echo "mountaincarve env: $venv (UV_PROJECT_ENVIRONMENT set for this shell)"
