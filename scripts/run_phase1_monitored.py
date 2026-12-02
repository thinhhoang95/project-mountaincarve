"""Phase 1 (+ optional Phase 2 extraction) on KDFW 18R ADS-B waves with live monitoring.

Writes ``output/YYYY-MM-DD_HHMM_<name>/`` with a ``README.md`` catalog, a per-experiment
markdown report and a ``monitor/phase1/`` run directory for the dashboard:

    uv run python scripts/run_phase1_monitored.py --explore-iters 4 --mm-iters 4
    uv run python -m mountaincarve.monitor --root output        # in another shell

Small defaults keep a smoke run to a few minutes; raise the counts for real runs.
"""

from __future__ import annotations

import argparse
import datetime as dt
import time
from pathlib import Path

from mountaincarve.adsb.airports import KDFW
from mountaincarve.adsb.waves import (
    build_waves_from_adsb,
    load_all_demand,
    make_kdfw_18r_env,
    select_benchmark_waves,
)
from mountaincarve.inner.sequencer import SequencerConfig
from mountaincarve.inner.simulator import StrangetideSimulator
from mountaincarve.monitor import RunRecorder
from mountaincarve.outer.phase1 import run_phase1
from mountaincarve.outer.schedule import Phase1Config


def _fmt(v: float | None, spec: str = ".1f") -> str:
    return "n/a" if v is None or v != v or v in (float("inf"), float("-inf")) else format(v, spec)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--name", default="phase1_monitored")
    ap.add_argument("--n-nominal", type=int, default=7)
    ap.add_argument("--n-burst", type=int, default=7)
    ap.add_argument("--max-flights", type=int, default=6)
    ap.add_argument("--cell-nm", type=float, default=2.0)
    ap.add_argument("--explore-iters", type=int, default=14)
    ap.add_argument("--mm-iters", type=int, default=8)
    ap.add_argument("--lam-final", type=float, default=12.0)
    ap.add_argument("--min-batch", type=int, default=6)
    ap.add_argument("--beam-width", type=int, default=2)
    ap.add_argument("--n-candidates", type=int, default=56)
    ap.add_argument("--top-k", type=int, default=5)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--no-1opt", action="store_true")
    ap.add_argument(
        "--extract", action="store_true", help="run Phase 2 extraction and log the chart"
    )
    ap.add_argument("--ablation", action="store_true",
                    help="record zero price and final price on the identical bank, then score their intersection")
    args = ap.parse_args()
    if args.ablation and (args.lam_final <= 0 or not args.extract):
        ap.error("--ablation requires a positive --lam-final and --extract")

    repo = Path(__file__).resolve().parents[1]
    stamp = dt.datetime.now().strftime("%Y-%m-%d_%H%M")
    out_dir = repo / "output" / f"{stamp}_{args.name}"
    out_dir.mkdir(parents=True, exist_ok=True)

    if args.ablation:
        from measure_route_shaping import Audit, report

        cases = []
        for name, lam in (("zero", 0.0), ("priced", args.lam_final)):
            case = out_dir / name
            case.mkdir(exist_ok=True)
            config = argparse.Namespace(**{**vars(args), "lam_final": lam})
            run_case(config, repo, case, stamp)
            cases.append(Audit(case))
        (out_dir / "exp03_paired.md").write_text(report(*cases), encoding="utf8")
        (out_dir / "README.md").write_text(
            "# Matched lambda ablation\n\n"
            "- [Zero-price run](zero/exp01_phase1_monitored.md)\n"
            "- [Priced run](priced/exp01_phase1_monitored.md)\n"
            "- [Paired comparison and completion counts](exp03_paired.md)\n",
            encoding="utf8",
        )
        print(f"Wrote {out_dir}")
        return
    run_case(args, repo, out_dir, stamp)


def run_case(args, repo: Path, out_dir: Path, stamp: str) -> None:
    env = make_kdfw_18r_env(cell_nm=args.cell_nm)
    df = load_all_demand(repo / "data" / "adsb" / "KDFW" / "demand")
    all_waves = build_waves_from_adsb(
        df, KDFW, "18R", env.frame, max_waves=40, max_flights=args.max_flights
    )
    bench = select_benchmark_waves(all_waves, n_nominal=args.n_nominal, n_burst=args.n_burst)
    sim = StrangetideSimulator(env)
    p1_cfg = Phase1Config(
        explore_iters=args.explore_iters,
        mm_iters=args.mm_iters,
        lam_final=args.lam_final,
        min_batch_size=args.min_batch,
    )
    seq_cfg = SequencerConfig(
        beam_width=args.beam_width,
        cps=2,
        n_candidates=args.n_candidates,
        top_k=args.top_k,
        eta_tol_s=35.0,
        run_1opt=not args.no_1opt,
        seed=args.seed,
    )

    t0 = time.perf_counter()
    with RunRecorder(
        out_dir / "monitor" / "phase1", name=f"{stamp} {args.name}", sim=sim, meta=vars(args)
    ) as rec:
        p1 = run_phase1(bench, env, sim, config=p1_cfg, seq_config=seq_cfg, observer=rec)
        chart = None
        if args.extract:
            from mountaincarve.chart.extract import extract_chart

            rec.set_status("phase2_extract")
            rec.note("Phase 2: extracting chart")
            chart = extract_chart(p1, env, sim, replay_prune=True, turn_in_mode="turn_in_node")
            rec.log_chart(chart, "extracted")
            from mountaincarve.chart.sequencer import ChartSequencerConfig, solve_wave_on_chart

            replay = []
            for wave in bench:
                if wave.wave_id not in p1.feasible_wave_ids:
                    continue
                result = solve_wave_on_chart(wave, chart, env, sim,
                    config=ChartSequencerConfig(turn_in_mode="turn_in_node", beam_width=2))
                replay.append({"wave": wave.wave_id, "complete": result.chart_only_feasible,
                               "off_chart": result.n_off_chart_interventions,
                               "reason": "; ".join(result.feasibility.reasons[:2])})
            rec.log_table("Chart-only replay", replay)
    wall = time.perf_counter() - t0

    lines = [
        f"# Experiment 1: Monitored Phase 1 on KDFW 18R ({stamp})",
        "",
        f"- Waves: {len(bench)} ({args.n_nominal} nominal, {args.n_burst} burst requested), "
        f"max {args.max_flights} flights per wave; wall {wall:.1f} s.",
        f"- Phase 1: explore_iters={args.explore_iters}, mm_iters={args.mm_iters}, "
        f"lam_final={args.lam_final}; sequencer beam={args.beam_width}, "
        f"candidates={args.n_candidates}, top_k={args.top_k}, seed={args.seed}.",
        f"- MM status: `{p1.mm_status}`, monotone: **{p1.mm_objective_monotone}**.",
        "- Monitor run dir: `monitor/phase1/` "
        "(view with `uv run python -m mountaincarve.monitor`).",
        "",
        "## Incomplete / infeasible waves (reported separately)",
        "",
        f"- Phase 1 off-chart interventions {sum(s.feasibility.n_off_chart for s in p1.solutions.values())}.",
        f"- Excluded from the MM cohort: {', '.join(p1.excluded_wave_ids) or 'none'}",
        "",
        "## Outer loop history (feasible cohort only for fuel / delay terms)",
        "",
        "| Iter | Stage | Eval | Feas | Infeas | Updates | Mean J_ops | Penalty excess "
        "| Total Obj | Rel dRho |",
        "| :---: | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |",
    ]
    for h in p1.history:
        lines.append(
            f"| {h.iteration} | {h.stage} | {h.n_waves_eval} | {h.n_feasible} | {h.n_infeasible} "
            f"| {h.n_accepted_updates} | {_fmt(h.mean_j_ops)} | {_fmt(h.penalty_excess)} "
            f"| {_fmt(h.total_objective)} | {h.rel_rho_change:.4f} |"
        )
    if chart is not None:
        lines += ["", f"## Phase 2 extraction: {chart.branch_count} branches", ""]
        lines += [
            f"- `{b.branch_id}` ({b.entry_fix}, support={b.support_count})"
            for b in chart.branches
        ]
        lines += ["", "## Chart-only replay", "",
                  "| Wave | Complete | Off-chart interventions | Failure |", "|---|---|---:|---|"]
        lines += [f"| {r['wave']} | {r['complete']} | {r['off_chart']} | {r['reason']} |" for r in replay]
        lines += ["", "## Extraction diagnostics", "",
                  f"Unassigned source flights {len(chart.unassigned)}.", ""]
        lines += [f"- {msg}" for msg in chart.validation] or ["All branch and transition checks passed."]
    (out_dir / "exp01_phase1_monitored.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (out_dir / "README.md").write_text(
        "\n".join(
            [
                f"# Monitored Phase 1 batch ({stamp})",
                "",
                "| Experiment | Report | Summary |",
                "| :--- | :--- | :--- |",
                f"| Phase 1 monitored | [exp01_phase1_monitored.md](exp01_phase1_monitored.md) "
                f"| {len(bench)} waves, MM {p1.mm_status}, monotone={p1.mm_objective_monotone}"
                f"{f', {chart.branch_count} branches' if chart is not None else ''} |",
                "",
                "Dashboard data: `monitor/phase1/` (manifest, events.jsonl, snapshots).",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    print(f"Wrote {out_dir}")


if __name__ == "__main__":
    main()
