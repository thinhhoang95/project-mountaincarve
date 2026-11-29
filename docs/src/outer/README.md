# Feature map: `src/mountaincarve/outer`

| Module | Plan | Status | Contents |
| :--- | :--- | :--- | :--- |
| `motifs.py` | §4.1, §5 | **done** | `MotifArchive` keyed by `(entry_fix, delay_bucket_30s)`, top-N frequency/cost ranking and stale-motif pruning |
| `schedule.py` | §4.1, §5 | **done** | `Phase1Config`, `AnnealStep`, `build_explore_schedule` (Stage A `lam=0` + Stage B continuation on `lam, alpha, eps, sigma` and progressive batching) |
| `phase1.py` | §4.1 | **done** | `run_phase1`: Stage 1 annealed exploration (blurred EMA density) followed by Stage 2 fixed-objective MM final stage (frozen bank/grid/G/params, exact touching-majorizer weights, incumbent retention, `mm_accept` monotone descent verification) |
