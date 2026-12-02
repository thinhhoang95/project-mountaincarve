For all implementation tasks, write the feature map (concisely) in `docs/src` (organized by directory, mirroring `src/mountaincarve`).
For all experiments, put run artifacts in `output/`. Each experiment batch goes in a timestamped folder (`output/YYYY-MM-DD_HHMM_<name>/`) with a `README.md` catalog summarizing the experiments, and a markdown file per experiment noting its results.
Report incomplete/infeasible waves and off-chart interventions separately from fuel and delay metrics (plan §3.2).
Run Python through the uv env: `uv run ...` with `UV_PROJECT_ENVIRONMENT` pointing at the env on C: (`. .\scripts\env.ps1` sets it; D: is exFAT so there is no `.venv` link). strangetide is linked from `../project-strangetide` via `scripts/link_strangetide.py`; do not vendor or copy it.
If Antigravity/Gemini subagent is involved, you can interact with it via the CLI by `C:\Users\hoang\AppData\Local\agy\bin\agy.exe -p "<review brief>" --model gemini-4-neon-high --mode plan --add-dir C:\Users\hoang\stwt\integ`.
The default run environment for mountaincarve code is `C:\Users\hoang\.venvs\mountaincarve`
On macOS the env is `~/.venvs/mountaincarve` (`source scripts/env.sh`); strangetide is built and linked by `scripts/build_strangetide_macos.sh` (build tree in `~/.cache/strangetide/macos-release`).
