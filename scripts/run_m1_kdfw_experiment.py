"""Milestone 0 + Milestone 1 experiment on real KDFW Runway 18R ADS-B arrival waves.

Runs:
1. Milestone 0: Unperturbed direct-flight pressure check + Stage 1 prescreen calibration.
2. Milestone 1: Four-way paired comparison on matched KDFW 18R two-stream (NW + SW)
   nominal and burst waves:
   - Free sequencer (lambda = 0)
   - Phase 1 Regularized trail-formation MM (Stage 1 explore + Stage 2 fixed-objective MM)
   - Phase 2 Extracted discrete chart (both ``turn_in_node`` and ``turn_in_distance`` modes)
   - Phase 2 Polished chart (``turn_in_node``)
   - Simple hand-designed two-stream merge chart
3. Robustness check: Shifted grid origin (+half-cell offset in x and y).

Writes timestamped experiment artifacts to ``output/YYYY-MM-DD_HHMM_kdfw_18r_m0_m1/``
with a ``README.md`` catalog and per-experiment markdown reports.
"""

from __future__ import annotations

import datetime as dt
import json
import time
from pathlib import Path

import numpy as np

from mountaincarve.adsb.airports import KDFW
from mountaincarve.adsb.waves import (
    build_waves_from_adsb,
    load_all_demand,
    make_kdfw_18r_env,
    select_benchmark_waves,
)
from mountaincarve.chart.extract import extract_chart
from mountaincarve.chart.polish import polish_chart
from mountaincarve.chart.sequencer import (
    ChartSequencerConfig,
    build_hand_designed_merge_chart,
    solve_wave_on_chart,
)
from mountaincarve.env import check_wave_feasibility
from mountaincarve.inner.candidates import generate_candidates
from mountaincarve.inner.prescreen import calibrate_prescreen
from mountaincarve.inner.sequencer import SequencerConfig, solve_wave
from mountaincarve.inner.simulator import StrangetideSimulator
from mountaincarve.metrics import PolicySummary, build_policy_eval, summarize_policy
from mountaincarve.outer.phase1 import run_phase1
from mountaincarve.outer.schedule import Phase1Config


def _fmt(val: float, spec: str = ".1f") -> str:
    return "n/a" if not np.isfinite(val) else format(val, spec)


def main() -> None:
    repo = Path(__file__).resolve().parents[1]
    demand_dir = repo / "data" / "adsb" / "KDFW" / "demand"
    stamp = dt.datetime.now().strftime("%Y-%m-%d_%H%M")
    out_dir = repo / "output" / f"{stamp}_kdfw_18r_m0_m1"
    out_dir.mkdir(parents=True, exist_ok=True)

    env = make_kdfw_18r_env(cell_nm=2.0)
    df = load_all_demand(demand_dir)
    all_waves = build_waves_from_adsb(df, KDFW, "18R", env.frame, max_waves=40, max_flights=7)
    bench = select_benchmark_waves(all_waves, n_nominal=3, n_burst=3, compress_burst_factor=0.75)
    sim = StrangetideSimulator(env)

    # ------------------------------------------------------------------
    # Experiment 1: Milestone 0 — Baseline Pressure & Prescreen Calibration
    # ------------------------------------------------------------------
    m0_lines = [
        "# Experiment 1: Milestone 0 — KDFW 18R Direct-Flight Pressure & Prescreen Calibration",
        "",
        f"Waves evaluated: {len(bench)} (3 burst, 3 nominal; 2 streams: NW & SW into KDFW 18R).",
        "",
        "## Unperturbed Direct-Flight Feasibility",
        "",
        "| Wave | Kind | Flights | Mean Gap (s) | Feasible | Sim Fail | Gate Fail | Keep-Out | Sep Conflicts |",
        "| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |",
    ]
    for w in bench:
        noms = sim.get_wave_nominals(w)
        rep = check_wave_feasibility(w, {fid: info.nominal_traj for fid, info in noms.items()}, env)
        m0_lines.append(
            f"| `{w.wave_id}` | {w.kind} | {len(w.flights)} | {w.source_meta.get('mean_gap_s', 0)} "
            f"| {rep.feasible} | {len(rep.sim_failures)} | {len(rep.gate_failures)} "
            f"| {len(rep.keepout_violations)} | {len(rep.separation_conflicts)} |"
        )

    # Prescreen calibration across 4 flights (2 NW, 2 SW) from the first burst wave
    m0_lines += [
        "",
        "## Stage 1 Kinematic Pre-Screen Calibration (Full-Candidate Strangetide Verification)",
        "",
        "| Flight | Stream | Target Delay (s) | Total | Stage-1 Pass | True Feasible | Feasible in Stage-1 | Feasible in Top-6 | Top-6 Miss | Mean ETA Err (s) |",
        "| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |",
    ]
    cal_wave = bench[0]
    cal_noms = sim.get_wave_nominals(cal_wave)
    cal_flights = [f for f in cal_wave.flights[:4]]
    for f in cal_flights:
        cands = generate_candidates(f, 45.0, n_candidates=30)
        cal = calibrate_prescreen(
            f, cands, cal_noms[f.flight_id], cal_noms[f.flight_id].t_nom_s + 45.0,
            [], cal_wave.wind, env, sim, eta_tol_s=35.0, top_k=6
        )
        m0_lines.append(
            f"| `{f.flight_id}` | {f.entry_fix} | 45.0 | {cal.n_total} | {cal.n_prescreen_passed} "
            f"| {cal.n_true_feasible} | {cal.n_feasible_in_prescreen} | {cal.n_feasible_in_topk} "
            f"| {cal.topk_miss} | {_fmt(cal.mean_eta_abs_err_s)} |"
        )
    (out_dir / "exp01_m0_calibration.md").write_text("\n".join(m0_lines) + "\n", encoding="utf-8")

    # ------------------------------------------------------------------
    # Experiment 2: Milestone 1 — Four-Way Paired Comparison
    # ------------------------------------------------------------------
    seq_cfg = SequencerConfig(beam_width=3, cps=2, n_candidates=36, top_k=6, eta_tol_s=35.0, run_1opt=True)

    # Policy 1: Free sequencer (lambda = 0)
    t0 = time.perf_counter()
    free_sols = [solve_wave(w, env, sim, config=seq_cfg) for w in bench]
    t_free = time.perf_counter() - t0
    free_evals = [
        build_policy_eval(
            w, s.trajectories, sim,
            complete_primary=s.feasible, feasible_with_fallback=s.feasible, n_off_chart=0, j_ops=s.j_ops,
        )
        for w, s in zip(bench, free_sols, strict=True)
    ]

    # Policy 2: Phase 1 Regularized Trail-Formation MM
    t0 = time.perf_counter()
    p1 = run_phase1(
        bench, env, sim,
        config=Phase1Config(explore_iters=4, mm_iters=5, lam_final=12.0, min_batch_size=4),
        seq_config=SequencerConfig(beam_width=2, cps=2, n_candidates=32, top_k=6, eta_tol_s=35.0, run_1opt=True),
    )
    t_p1 = time.perf_counter() - t0
    p1_evals = [
        build_policy_eval(
            w, p1.solutions[w.wave_id].trajectories, sim,
            complete_primary=p1.solutions[w.wave_id].feasible,
            feasible_with_fallback=p1.solutions[w.wave_id].feasible,
            n_off_chart=0,
            j_ops=p1.solutions[w.wave_id].j_ops,
        )
        for w in bench
    ]

    # Policy 3a/3b: Phase 2 Extracted Chart (turn_in_node & turn_in_distance) + optional fallback audit
    t0 = time.perf_counter()
    chart = extract_chart(p1, env, sim, replay_prune=True, turn_in_mode="turn_in_node")
    t_extract = time.perf_counter() - t0

    p2_node_sols = [
        solve_wave_on_chart(
            w, chart, env, sim,
            config=ChartSequencerConfig(turn_in_mode="turn_in_node", beam_width=3, cps=2, allow_off_chart_fallback=True),
        )
        for w in bench
    ]
    p2_node_evals = [
        build_policy_eval(
            w, s.trajectories, sim,
            complete_primary=s.chart_only_feasible,
            feasible_with_fallback=s.feasible_with_fallback,
            n_off_chart=s.n_off_chart_interventions,
            j_ops=s.j_ops,
        )
        for w, s in zip(bench, p2_node_sols, strict=True)
    ]

    p2_dist_sols = [
        solve_wave_on_chart(
            w, chart, env, sim,
            config=ChartSequencerConfig(turn_in_mode="turn_in_distance", beam_width=3, cps=2, allow_off_chart_fallback=True),
        )
        for w in bench
    ]
    p2_dist_evals = [
        build_policy_eval(
            w, s.trajectories, sim,
            complete_primary=s.chart_only_feasible,
            feasible_with_fallback=s.feasible_with_fallback,
            n_off_chart=s.n_off_chart_interventions,
            j_ops=s.j_ops,
        )
        for w, s in zip(bench, p2_dist_sols, strict=True)
    ]

    # Policy 3c: Polished Phase 2 Chart (turn_in_node)
    pol = polish_chart(chart, bench, env, sim, max_evals=12, step_nm=1.5, turn_in_mode="turn_in_node")
    p2_pol_sols = [
        solve_wave_on_chart(
            w, pol.chart, env, sim,
            config=ChartSequencerConfig(turn_in_mode="turn_in_node", beam_width=3, cps=2, allow_off_chart_fallback=True),
        )
        for w in bench
    ]
    p2_pol_evals = [
        build_policy_eval(
            w, s.trajectories, sim,
            complete_primary=s.chart_only_feasible,
            feasible_with_fallback=s.feasible_with_fallback,
            n_off_chart=s.n_off_chart_interventions,
            j_ops=s.j_ops,
        )
        for w, s in zip(bench, p2_pol_sols, strict=True)
    ]

    # Policy 4: Simple Hand-Designed Two-Stream Merge Chart
    hand_chart = build_hand_designed_merge_chart(bench, env)
    hand_sols = [
        solve_wave_on_chart(
            w, hand_chart, env, sim,
            config=ChartSequencerConfig(turn_in_mode="turn_in_node", beam_width=3, cps=2, allow_off_chart_fallback=True),
        )
        for w in bench
    ]
    hand_evals = [
        build_policy_eval(
            w, s.trajectories, sim,
            complete_primary=s.chart_only_feasible,
            feasible_with_fallback=s.feasible_with_fallback,
            n_off_chart=s.n_off_chart_interventions,
            j_ops=s.j_ops,
        )
        for w, s in zip(bench, hand_sols, strict=True)
    ]

    # Mutually feasible wave set across all primary policies for strictly paired fuel/delay
    all_policy_evals = [
        ("Free (lambda=0)", free_evals, None),
        ("Phase 1 MM (lambda=12)", p1_evals, None),
        ("Phase 2 Chart (turn_in_node)", p2_node_evals, chart.branch_count),
        ("Phase 2 Chart (turn_in_distance)", p2_dist_evals, chart.branch_count),
        ("Phase 2 Polished (turn_in_node)", p2_pol_evals, pol.chart.branch_count),
        ("Hand-Designed Merge (turn_in_node)", hand_evals, hand_chart.branch_count),
    ]
    paired_ids = set(w.wave_id for w in bench)
    for _name, evs, _bc in all_policy_evals:
        paired_ids &= {e.wave_id for e in evs if e.complete_primary}

    summaries_all: list[PolicySummary] = [
        summarize_policy(name, evs, env, branch_count=bc, paired_wave_ids=None)
        for name, evs, bc in all_policy_evals
    ]
    summaries_paired: list[PolicySummary] = [
        summarize_policy(name, evs, env, branch_count=bc, paired_wave_ids=paired_ids)
        for name, evs, bc in all_policy_evals
    ]

    m1_lines = [
        "# Experiment 2: Milestone 1 — Four-Way Paired Comparison on KDFW 18R ADS-B Waves",
        "",
        f"- Waves: {len(bench)} (3 burst, 3 nominal); mutually feasible paired waves across all policies: **{len(paired_ids)}/{len(bench)}**.",
        f"- Phase 1 Stage 2 Fixed-Objective MM monotone: **{p1.mm_objective_monotone}** (wall: {t_p1:.1f}s; free: {t_free:.1f}s; extraction: {t_extract:.1f}s).",
        f"- Extracted branches: **{chart.branch_count}** (`{', '.join(b.branch_id for b in chart.branches)}`).",
        f"- Polish improvements: {pol.n_improvements} in {pol.n_evals} evals (complete waves: {pol.initial_complete_waves} -> {pol.final_complete_waves}).",
        "",
        "## Primary Gate: Completion & Separate Off-Chart / Incomplete Reporting (§3.2, §6 M1)",
        "",
        "| Policy | Complete (Primary) | Incomplete | Fallback-Recovered Waves | Off-Chart Flights | Branches |",
        "| :--- | :---: | :---: | :---: | :---: | :---: |",
    ]
    for s in summaries_all:
        bc_str = "-" if s.branch_count is None else str(s.branch_count)
        m1_lines.append(
            f"| {s.policy_name} | {s.n_complete}/{s.n_waves} | {s.n_incomplete} "
            f"| {s.n_fallback_waves} | {s.n_off_chart_flights} | {bc_str} |"
        )

    m1_lines += [
        "",
        f"## Paired Operational & Upstream Consolidation Metrics (Mutually Feasible Set: {len(paired_ids)} Waves)",
        "",
        "| Policy | Mean Fuel (kg) | Mean Delay (s) | p90 Delay (s) | Max Delay (s) | Upstream Cells | Eff. Cells (1/HHI) |",
        "| :--- | :---: | :---: | :---: | :---: | :---: | :---: |",
    ]
    for s in summaries_paired:
        m1_lines.append(
            f"| {s.policy_name} | {_fmt(s.mean_fuel_kg)} | {_fmt(s.mean_delay_s)} "
            f"| {_fmt(s.p90_delay_s)} | {_fmt(s.max_delay_s)} | {s.upstream_occupied_cells} "
            f"| {_fmt(s.upstream_effective_cells)} |"
        )

    m1_lines += [
        "",
        "## Phase 1 Outer Loop History",
        "",
        "| Iter | Stage | Eval | Feas | Infeas | Updates | Mean J_ops | Penalty | Total Obj | Rel dRho | Motifs |",
        "| :---: | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |",
    ]
    for h in p1.history:
        m1_lines.append(
            f"| {h.iteration} | {h.stage} | {h.n_waves_eval} | {h.n_feasible} | {h.n_infeasible} "
            f"| {h.n_accepted_updates} | {_fmt(h.mean_j_ops)} | {_fmt(h.penalty)} | {_fmt(h.total_objective)} "
            f"| {h.rel_rho_change:.4f} | {h.motif_count} |"
        )

    if chart.pruning_log:
        m1_lines += ["", "## Replay-Gated Pruning Log (§4.2)", ""]
        for pd in chart.pruning_log:
            m1_lines.append(
                f"- `{pd.branch_id}` ({pd.entry_fix}, support={pd.support_count}): pruned={pd.pruned} — {pd.reason}"
            )

    (out_dir / "exp02_m1_four_way.md").write_text("\n".join(m1_lines) + "\n", encoding="utf-8")

    # ------------------------------------------------------------------
    # Experiment 3: Shifted-Grid Origin Robustness Check (§6 M1)
    # ------------------------------------------------------------------
    env_shift = make_kdfw_18r_env(cell_nm=2.0, x_shift_nm=1.0, y_shift_nm=1.0)
    sim_shift = StrangetideSimulator(env_shift)
    p1_shift = run_phase1(
        bench, env_shift, sim_shift,
        config=Phase1Config(explore_iters=3, mm_iters=4, lam_final=12.0, min_batch_size=4),
        seq_config=SequencerConfig(beam_width=2, cps=2, n_candidates=28, top_k=5, eta_tol_s=35.0, run_1opt=False, seed=7),
    )
    chart_shift = extract_chart(p1_shift, env_shift, sim_shift, replay_prune=True, turn_in_mode="turn_in_node")
    shift_lines = [
        "# Experiment 3: Shifted-Grid Origin & Seed Robustness Check (§6 M1)",
        "",
        "Shifted grid origin by `(+1.0 NM, +1.0 NM)` (half-cell offset on 2 NM grid) with seed=7.",
        "",
        f"- Baseline Phase 1 feasible: {len(p1.feasible_wave_ids)}/{len(bench)}, monotone={p1.mm_objective_monotone}, extracted branches={chart.branch_count}.",
        f"- Shifted Phase 1 feasible: {len(p1_shift.feasible_wave_ids)}/{len(bench)}, monotone={p1_shift.mm_objective_monotone}, extracted branches={chart_shift.branch_count}.",
    ]
    (out_dir / "exp03_shifted_grid_robustness.md").write_text("\n".join(shift_lines) + "\n", encoding="utf-8")

    # Save structured summary JSON + README catalog
    catalog = [
        f"# KDFW 18R Milestone 0 & Milestone 1 Experiment Batch ({stamp})",
        "",
        "Real KDFW Runway 18R two-stream (NW + SW) ADS-B arrival waves evaluated through Strangetide 4D physics.",
        "",
        "| Experiment | Report | Summary |",
        "| :--- | :--- | :--- |",
        "| M0 Calibration | [exp01_m0_calibration.md](exp01_m0_calibration.md) | Unperturbed direct-flight separation pressure & Stage 1 prescreen calibration |",
        f"| M1 Four-Way Paired | [exp02_m1_four_way.md](exp02_m1_four_way.md) | Free vs Phase 1 MM (monotone={p1.mm_objective_monotone}) vs Phase 2 Chart ({chart.branch_count} branches) vs Hand Merge |",
        f"| M1 Shifted-Grid Check | [exp03_shifted_grid_robustness.md](exp03_shifted_grid_robustness.md) | Half-cell shifted grid + new seed: monotone={p1_shift.mm_objective_monotone}, branches={chart_shift.branch_count} |",
    ]
    (out_dir / "README.md").write_text("\n".join(catalog) + "\n", encoding="utf-8")
    (out_dir / "summary.json").write_text(
        json.dumps(
            {
                "output_dir": str(out_dir),
                "n_waves": len(bench),
                "paired_waves": sorted(paired_ids),
                "p1_monotone": p1.mm_objective_monotone,
                "p1_shift_monotone": p1_shift.mm_objective_monotone,
                "extracted_branches": [b.branch_id for b in chart.branches],
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    print(f"Wrote experiment batch to {out_dir}")


if __name__ == "__main__":
    main()
