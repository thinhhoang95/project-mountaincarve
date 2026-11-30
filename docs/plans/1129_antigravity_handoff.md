# Antigravity handoff: make emergent route shaping work

You are orchestrating a two-stage job in `D:\project-mountaincarve`. Read `AGENTS.md`, then the
task brief `docs/plans/1129_emergent_route_shaping_brief.md` (context, goal, design, acceptance).
The working tree has uncommitted work on `main` that the job builds on. Do not commit, push,
stash, reset or switch branches.

## Stage 1: Gemini diagnosis and objectives (you, Gemini; read-only)

Inspect the code and the evidence before anything is changed. Find the potential causes of:
- why routes barely change across outer iterations;
- why MM accepts 0–1 updates;
- why burst waves stay infeasible ("missing 6 flights");
- why the default route from SW entries is unflyable.

Where to look:
- **Code:** `src/mountaincarve/inner/` (`simulator.py`, `candidates.py`, `prescreen.py`,
  `sequencer.py`, `grammar.py`), `outer/phase1.py`, `outer/schedule.py`, `env.py`,
  `chart/extract.py`.
- **Evidence:** the smoke batches `output/2026-11-29_1240_phase1_monitor_smoke/` and
  `output/2026-11-29_1741_direct_intercept_default/`. Each has a report md, plus
  `monitor/phase1/manifest.json` and `snapshots/iter_*.json` holding per-iteration plans,
  edit chains and infeasibility reasons.
- **Prior review:** `docs/reviews/2026-11-29_codex_tma_design_impl_review.md`.
- **Strangetide** (the simulator): linked from `D:\project-strangetide`. Read only.

Rank the causes with file:line evidence and say how sure you are of each. Then turn the
brief's design into a clear, ordered set of objectives for the implementer, each with
measurable passing criteria (numbers, the command that measures it, and the batch it is
checked on). Keep the brief's rule: no shape templates or entry-specific heuristics; only
physics and procedure rules may be encoded.

Write the result to `docs/reviews/2026-11-29_gemini_emergence_diagnosis.md`.

## Stage 2: implementation by GPT 6.2 Astra through Codex CLI

After stage 1 is written, drive the implementation with Codex CLI, model `gpt-6.2-astra`, for
example:

    codex exec -m gpt-6.2-astra -s workspace-write -C D:\project-mountaincarve "<instructions>"

- If the sandbox blocks the Python env, add `--add-dir C:\Users\hoang\.venvs\mountaincarve`
  plus the uv cache directory.
- Give Codex the brief, the diagnosis file and the objectives. Have it work one objective at a
  time.
- Python runs via `. .\scripts\env.ps1` then `uv run --no-sync ...`.
- After each objective, run a monitored batch (`scripts/run_phase1_monitored.py --extract`,
  which writes `output/YYYY-MM-DD_HHMM_<name>/`) and the test suite
  (`uv run --no-sync pytest -q`).
- Check its results against the passing criteria yourself. If a criterion fails, send Codex
  back with the evidence (`codex exec resume --last` or a new exec) until it passes, or until
  the failure is shown to be infeasible with evidence. Do not accept loosened tolerances or
  tests weakened just to pass.
- Codex must:
  - update the docs feature map in `docs/src` for changed modules;
  - write one md per experiment plus a README catalog in each output batch, with infeasible
    waves reported separately from fuel and delay;
  - list any test it rewrote, and why.

## Final report

Write `docs/reviews/2026-11-29_emergence_impl_report.md`, covering:
- the objectives with pass/fail and measured numbers;
- what changed (files);
- the output batches;
- tests status;
- open problems.

End your reply with that file's path.
