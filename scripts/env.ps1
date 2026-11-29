# Dot-source from the repo root to use the mountaincarve uv env on C: in this shell:
#
#     . .\scripts\env.ps1
#
# D: is exFAT (no junctions/symlinks), so `.venv` cannot point at C:. Instead this
# sets UV_PROJECT_ENVIRONMENT for the current session only, so `uv sync` / `uv run`
# target C:\Users\<you>\.venvs\mountaincarve, and activates it. Override the
# location with $env:MOUNTAINCARVE_VENV before dot-sourcing.

$venv = if ($env:MOUNTAINCARVE_VENV) { $env:MOUNTAINCARVE_VENV } else { Join-Path $env:USERPROFILE ".venvs\mountaincarve" }
$env:UV_PROJECT_ENVIRONMENT = $venv

if (-not (Test-Path (Join-Path $venv "Scripts\python.exe"))) {
    New-Item -ItemType Directory -Force (Split-Path $venv) | Out-Null
    uv venv $venv --python 3.13 --prompt mountaincarve
}
& (Join-Path $venv "Scripts\Activate.ps1")
Write-Host "mountaincarve env: $venv (UV_PROJECT_ENVIRONMENT set for this session)"
