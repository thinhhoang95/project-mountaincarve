"""Controlled ablation harness for the three improvement ideas on KDFW 18R.

Experiments:
- baseline : Re-extract & evaluate 2026-11-30_1726_intercept_reuse_56x22_priced (6 waves,
             explore_iters=10, mm_iters=12, lam_final=12.0, w_cross=40.0)
- idea1    : More training waves — 14 waves (7 nominal + 7 burst), explore_iters=10, mm_iters=8
- idea2    : Longer Stage 1 exploration — 6 waves, explore_iters=14, mm_iters=8
- idea3a   : Higher Phase 1 crossing penalty — 6 waves, w_cross=150.0, explore_iters=10, mm_iters=8

Every experiment evaluates BOTH the raw merge-tree extracted chart AND the Phase 2
altitude-window-deconflicted chart (Idea 3b) on:
  1. Its own in-sample training waves
  2. The EXACT SAME 20-wave disjoint held-out test set (10 nominal + 10 burst)
"""
from __future__ import annotations

import argparse
import dataclasses
import json
import math
import sys
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np

REPO = Path(__file__).resolve().parents[2]
OUT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(REPO / "scripts"))

from measure_route_shaping import Audit, decode_chain  # noqa: E402
from mountaincarve.adsb.airports import KDFW  # noqa: E402
from mountaincarve.adsb.waves import (  # noqa: E402
    build_waves_from_adsb,
    load_all_demand,
    make_kdfw_18r_env,
    select_benchmark_waves,
)
from mountaincarve.chart.extract import (  # noqa: E402
    ProcedureChart,
    deconflict_crossing_altitudes,
    extract_chart,
)
from mountaincarve.chart.sequencer import ChartSequencerConfig, solve_wave_on_chart  # noqa: E402
from mountaincarve.env import (  # noqa: E402
    ArrivalWave,
    FeasibilityReport,
    OpsCostWeights,
    TmaEnvironment,
    count_coaltitude_crossings,
    wave_occupancy,
    wave_ops_cost,
)
from mountaincarve.inner.sequencer import SequencerConfig, WaveSolution  # noqa: E402
from mountaincarve.inner.simulator import StrangetideSimulator  # noqa: E402
from mountaincarve.monitor import RunRecorder  # noqa: E402
from mountaincarve.outer.phase1 import Phase1Result, run_phase1  # noqa: E402
from mountaincarve.outer.schedule import Phase1Config  # noqa: E402


def _raw_wave_key(wave_id: str) -> str:
    return wave_id.split("KDFW_")[1]


def build_common_splits(env: TmaEnvironment) -> tuple[list[ArrivalWave], list[ArrivalWave], list[ArrivalWave]]:
    """Return (train_6, train_14, heldout_20) with heldout_20 strictly disjoint from both."""
    df = load_all_demand(REPO / "data" / "adsb" / "KDFW" / "demand")
    w40 = build_waves_from_adsb(df, KDFW, "18R", env.frame, max_waves=40, max_flights=6)
    w100 = build_waves_from_adsb(df, KDFW, "18R", env.frame, max_waves=100, max_flights=6)
    train_6 = select_benchmark_waves(w40, n_nominal=3, n_burst=3)
    train_14 = select_benchmark_waves(w40, n_nominal=7, n_burst=7)
    used = {_raw_wave_key(w.wave_id) for w in train_6} | {_raw_wave_key(w.wave_id) for w in train_14}
    unseen = [w for w in w100 if _raw_wave_key(w.wave_id) not in used]
    ho_nom = [w for w in unseen if w.kind != "burst"][:10]
    ho_burst = [w for w in unseen if w.kind == "burst"][:10]
    heldout_20 = ho_nom + ho_burst
    return train_6, train_14, heldout_20


def load_baseline_phase1() -> tuple[TmaEnvironment, StrangetideSimulator, Any]:
    """Reconstruct Phase1Result-like object from 2026-11-30_1726_intercept_reuse_56x22_priced."""
    src_run = REPO / "output" / "2026-11-30_1726_intercept_reuse_56x22_priced"
    audit = Audit(src_run)
    env = audit.env
    sim = audit.sim
    trajs: dict[str, WaveSolution] = {}
    rho = env.grid.zeros()
    for wid, w in audit.waves.items():
        row = audit.snapshots[-1]["waves"][wid]
        chains = {r["flight_id"]: decode_chain(r["chain"]) for r in row["flights"]}
        tracks = {
            f.flight_id: sim.simulate_chains_batch(f, [chains[f.flight_id]], w.wind)[0]
            for f in w.flights
        }
        noms = sim.get_wave_nominals(w)
        j_ops = wave_ops_cost(tracks, {fid: n.t_nom_s for fid, n in noms.items()}, env)
        drho = wave_occupancy(tracks, env.grid)
        order = tuple(sorted(tracks, key=lambda fid: (tracks[fid].faf_time_s, fid)))
        trajs[wid] = WaveSolution(
            wave_id=wid,
            feasible=True,
            trajectories=tracks,
            chains=chains,
            feasibility=FeasibilityReport(feasible=True),
            j_ops=j_ops,
            drho=drho,
            surrogate=j_ops,
            sequence_order=order,
        )
        rho += drho
    rho_mean = rho / len(trajs)
    p1_res = SimpleNamespace(
        waves=list(audit.waves.values()),
        feasible_wave_ids=list(trajs),
        excluded_wave_ids=[],
        solutions=trajs,
        rho=rho_mean,
        mm_status="full_bank",
        mm_objective_monotone=True,
        history=[],
    )
    return env, sim, p1_res


def eval_chart_on_waves(
    chart: ProcedureChart,
    waves: list[ArrivalWave],
    env: TmaEnvironment,
    sim: StrangetideSimulator,
) -> dict[str, Any]:
    cfg = ChartSequencerConfig(turn_in_mode="turn_in_node", beam_width=2, cps=2)
    rows = []
    fuels = []
    delays = []
    j_ops_list = []
    crossings_list = []
    nom_ok = 0
    nom_tot = 0
    burst_ok = 0
    burst_tot = 0
    off_chart = 0
    excl_nm = float(env.faf_gate.min_stabilized_nm) + 0.5

    for w in waves:
        sol = solve_wave_on_chart(w, chart, env, sim, config=cfg)
        off_chart += sol.n_off_chart_interventions
        if w.kind == "burst":
            burst_tot += 1
        else:
            nom_tot += 1
        if sol.chart_only_feasible:
            if w.kind == "burst":
                burst_ok += 1
            else:
                nom_ok += 1
            noms = sim.get_wave_nominals(w)
            f_kg = sum(tr.fuel_kg for tr in sol.trajectories.values())
            d_s = sum(max(0.0, tr.faf_time_s - noms[fid].t_nom_s) for fid, tr in sol.trajectories.items())
            n_cr = count_coaltitude_crossings(
                list(sol.trajectories.values()),
                vertical_thresh_ft=env.vertical_sep_ft,
                exclude_final_nm=excl_nm,
            )
            fuels.append(f_kg)
            delays.append(d_s)
            j_ops_list.append(sol.j_ops)
            crossings_list.append(n_cr)
            rows.append(
                {
                    "wave_id": w.wave_id,
                    "kind": w.kind,
                    "complete": True,
                    "off_chart": sol.n_off_chart_interventions,
                    "fuel_kg": round(f_kg, 1),
                    "delay_s": round(d_s, 1),
                    "j_ops": round(sol.j_ops, 1),
                    "in_wave_crossings": n_cr,
                    "reason": "",
                }
            )
        else:
            rows.append(
                {
                    "wave_id": w.wave_id,
                    "kind": w.kind,
                    "complete": False,
                    "off_chart": sol.n_off_chart_interventions,
                    "fuel_kg": None,
                    "delay_s": None,
                    "j_ops": None,
                    "in_wave_crossings": None,
                    "reason": "; ".join(sol.feasibility.reasons[:2]),
                }
            )

    return {
        "n_total": len(waves),
        "n_complete": nom_ok + burst_ok,
        "n_incomplete": len(waves) - (nom_ok + burst_ok),
        "nom_complete": nom_ok,
        "nom_total": nom_tot,
        "burst_complete": burst_ok,
        "burst_total": burst_tot,
        "off_chart_interventions": off_chart,
        "mean_fuel_kg": round(float(np.mean(fuels)), 1) if fuels else None,
        "mean_delay_s": round(float(np.mean(delays)), 1) if delays else None,
        "mean_j_ops": round(float(np.mean(j_ops_list)), 1) if j_ops_list else None,
        "total_in_wave_crossings": int(sum(crossings_list)),
        "rows": rows,
    }


def summarize_chart(chart: ProcedureChart) -> dict[str, Any]:
    cross_v = [v for v in chart.validation if v.startswith("crossing_altitude:")]
    other_v = [v for v in chart.validation if not v.startswith("crossing_altitude:")]
    constrained_nodes = sum(
        1
        for b in chart.branches
        for nd in b.nodes
        if nd.alt_min_ft is not None or nd.alt_max_ft is not None
    )
    return {
        "branch_count": chart.branch_count,
        "singletons": sum(1 for b in chart.branches if b.support_count == 1),
        "unassigned": len(chart.unassigned),
        "crossing_findings": len(cross_v),
        "other_findings": len(other_v),
        "constrained_nodes": constrained_nodes,
        "branches": [
            {
                "id": b.branch_id,
                "fix": b.entry_fix,
                "support": b.support_count,
                "edge_sup": round(b.transition_support, 2) if math.isfinite(b.transition_support) else None,
                "turn_sup": round(b.turn_support, 2) if math.isfinite(b.turn_support) else None,
                "nodes": " -> ".join(
                    f"{n.ident}({n.x_nm:.1f},{n.y_nm:.1f}"
                    + (f",>={n.alt_min_ft:.0f}" if n.alt_min_ft is not None else "")
                    + (f",<={n.alt_max_ft:.0f}" if n.alt_max_ft is not None else "")
                    + ")"
                    for n in b.nodes
                ),
            }
            for b in chart.branches
        ],
        "validation": list(chart.validation),
    }


def write_exp_markdown(path: Path, title: str, data: dict[str, Any]) -> None:
    lines = [
        f"# {title}",
        "",
        "## Configuration & Phase 1 Summary",
        "",
        f"- Training waves: **{data['n_train_waves']}** ({data['n_train_nom']} nominal, {data['n_train_burst']} burst)",
        f"- Phase 1 config: `explore_iters={data['explore_iters']}`, `mm_iters={data['mm_iters']}`, "
        f"`lam_final={data['lam_final']}`, `w_cross={data['w_cross']}`, `n_candidates={data['n_candidates']}`, `beam_width={data['beam_width']}`",
        f"- Wall time: **{data['wall_s']:.1f} s**",
        f"- MM status: `{data['mm_status']}`, monotone: **{data['mm_monotone']}**",
        "",
        "### Phase 1 Incomplete / Infeasible & Off-Chart (reported separately)",
        "",
        f"- Feasible training waves: **{data['p1_feasible']}/{data['n_train_waves']}**",
        f"- Excluded / infeasible waves: **{data['p1_excluded']}**",
        f"- Phase 1 off-chart interventions: **{data['p1_off_chart']}**",
        "",
    ]

    for tag, label in (("raw", "Raw Merge-Tree Chart"), ("deconflicted", "Phase 2 Altitude-Window Deconflicted Chart")):
        blk = data[tag]
        ch = blk["chart"]
        ins = blk["in_sample"]
        ho = blk["heldout_20"]
        lines += [
            f"## {label}",
            "",
            f"- Branches: **{ch['branch_count']}** (singletons: **{ch['singletons']}**, unassigned source flights: **{ch['unassigned']}**, altitude-constrained waypoints: **{ch['constrained_nodes']}**)",
            f"- Validation findings: **{ch['crossing_findings']}** `crossing_altitude`, **{ch['other_findings']}** other",
            "",
            "### Completion & Off-Chart Interventions (reported separately)",
            "",
            f"- In-sample chart-only completion: **{ins['n_complete']}/{ins['n_total']}** (incomplete: **{ins['n_incomplete']}**, off-chart: **{ins['off_chart_interventions']}**)",
            f"- Disjoint 20-wave held-out completion: **{ho['n_complete']}/{ho['n_total']}** "
            f"(**{ho['nom_complete']}/{ho['nom_total']}** nominal, **{ho['burst_complete']}/{ho['burst_total']}** burst; "
            f"incomplete: **{ho['n_incomplete']}**, off-chart: **{ho['off_chart_interventions']}**)",
            "",
            "### Fuel, Delay & In-Wave Crossings (completed waves only)",
            "",
            f"- In-sample (completed): mean fuel **{ins['mean_fuel_kg']} kg**, mean delay **{ins['mean_delay_s']} s**, mean `J_ops` **{ins['mean_j_ops']}**, total in-wave crossings **{ins['total_in_wave_crossings']}**",
            f"- Held-out 20 (completed): mean fuel **{ho['mean_fuel_kg']} kg**, mean delay **{ho['mean_delay_s']} s**, mean `J_ops` **{ho['mean_j_ops']}**, total in-wave crossings **{ho['total_in_wave_crossings']}**",
            "",
            "### Extracted Branches",
            "",
        ]
        for b in ch["branches"]:
            lines.append(
                f"- `{b['id']}` (sup={b['support']}, edge={b['edge_sup']}, turn={b['turn_sup']}): {b['nodes']}"
            )
        lines += ["", "### Validation Findings", ""]
        lines += [f"- {v}" for v in ch["validation"]] or ["- None"]
        lines += [
            "",
            "### Held-Out 20-Wave Replay Breakdown",
            "",
            "| Wave | Kind | Complete | Off-chart | Fuel (kg) | Delay (s) | Crossings | Failure |",
            "| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :--- |",
        ]
        for r in ho["rows"]:
            lines.append(
                f"| {r['wave_id']} | {r['kind']} | {r['complete']} | {r['off_chart']} | "
                f"{r['fuel_kg'] if r['fuel_kg'] is not None else '-'} | "
                f"{r['delay_s'] if r['delay_s'] is not None else '-'} | "
                f"{r['in_wave_crossings'] if r['in_wave_crossings'] is not None else '-'} | {r['reason']} |"
            )
        lines.append("")

    path.write_text("\n".join(lines) + "\n", encoding="utf8")


def evaluate_and_save(
    exp_key: str,
    title: str,
    p1_res: Any,
    env: TmaEnvironment,
    sim: StrangetideSimulator,
    train_waves: list[ArrivalWave],
    heldout_20: list[ArrivalWave],
    meta: dict[str, Any],
) -> dict[str, Any]:
    # Evaluate on standard baseline env weights (w_cross=40) for apples-to-apples J_ops comparison
    eval_env = make_kdfw_18r_env(cell_nm=env.grid.cell_nm)
    eval_sim = StrangetideSimulator(eval_env)

    t_ext = time.perf_counter()
    chart_raw = extract_chart(p1_res, env, sim, replay_prune=True, turn_in_mode="turn_in_node")
    chart_dec = deconflict_crossing_altitudes(chart_raw, env)
    ext_s = time.perf_counter() - t_ext

    res = {
        **meta,
        "extract_s": round(ext_s, 1),
        "p1_feasible": len(p1_res.feasible_wave_ids),
        "p1_excluded": len(getattr(p1_res, "excluded_wave_ids", ())),
        "p1_off_chart": sum(s.feasibility.n_off_chart for s in p1_res.solutions.values()),
        "mm_status": getattr(p1_res, "mm_status", "unknown"),
        "mm_monotone": getattr(p1_res, "mm_objective_monotone", True),
        "raw": {
            "chart": summarize_chart(chart_raw),
            "in_sample": eval_chart_on_waves(chart_raw, train_waves, eval_env, eval_sim),
            "heldout_20": eval_chart_on_waves(chart_raw, heldout_20, eval_env, eval_sim),
        },
        "deconflicted": {
            "chart": summarize_chart(chart_dec),
            "in_sample": eval_chart_on_waves(chart_dec, train_waves, eval_env, eval_sim),
            "heldout_20": eval_chart_on_waves(chart_dec, heldout_20, eval_env, eval_sim),
        },
    }

    (OUT_DIR / f"{exp_key}.json").write_text(json.dumps(res, indent=2), encoding="utf8")
    write_exp_markdown(OUT_DIR / f"{exp_key}.md", title, res)
    print(
        f"[{exp_key}] RAW: branches={res['raw']['chart']['branch_count']} "
        f"cross={res['raw']['chart']['crossing_findings']} "
        f"in={res['raw']['in_sample']['n_complete']}/{res['raw']['in_sample']['n_total']} "
        f"ho20={res['raw']['heldout_20']['n_complete']}/20 "
        f"(nom {res['raw']['heldout_20']['nom_complete']}/10, burst {res['raw']['heldout_20']['burst_complete']}/10)"
    )
    print(
        f"[{exp_key}] DEC: branches={res['deconflicted']['chart']['branch_count']} "
        f"cross={res['deconflicted']['chart']['crossing_findings']} "
        f"in={res['deconflicted']['in_sample']['n_complete']}/{res['deconflicted']['in_sample']['n_total']} "
        f"ho20={res['deconflicted']['heldout_20']['n_complete']}/20 "
        f"(nom {res['deconflicted']['heldout_20']['nom_complete']}/10, burst {res['deconflicted']['heldout_20']['burst_complete']}/10)"
    )
    return res


def run_phase1_exp(
    exp_key: str,
    title: str,
    train_waves: list[ArrivalWave],
    heldout_20: list[ArrivalWave],
    *,
    explore_iters: int,
    mm_iters: int,
    min_batch_size: int,
    w_cross: float = 40.0,
    lam_final: float = 12.0,
    n_candidates: int = 56,
    top_k: int = 5,
    beam_width: int = 2,
) -> None:
    base_env = make_kdfw_18r_env(cell_nm=2.0)
    env = dataclasses.replace(
        base_env,
        cost_weights=OpsCostWeights(
            w_fuel=base_env.cost_weights.w_fuel,
            w_delay=base_env.cost_weights.w_delay,
            w_tok=base_env.cost_weights.w_tok,
            w_cross=w_cross,
        ),
    )
    sim = StrangetideSimulator(env)
    p1_cfg = Phase1Config(
        explore_iters=explore_iters,
        mm_iters=mm_iters,
        lam_final=lam_final,
        min_batch_size=min_batch_size,
    )
    seq_cfg = SequencerConfig(
        beam_width=beam_width,
        cps=2,
        n_candidates=n_candidates,
        top_k=top_k,
        eta_tol_s=35.0,
        run_1opt=True,
        seed=0,
    )
    t0 = time.perf_counter()
    with RunRecorder(OUT_DIR / "monitor" / exp_key, name=exp_key, sim=sim) as rec:
        p1 = run_phase1(train_waves, env, sim, config=p1_cfg, seq_config=seq_cfg, observer=rec)
        chart = extract_chart(p1, env, sim, replay_prune=True, turn_in_mode="turn_in_node")
        rec.log_chart(chart, "extracted")
    wall_s = time.perf_counter() - t0
    meta = {
        "exp_key": exp_key,
        "n_train_waves": len(train_waves),
        "n_train_nom": sum(w.kind != "burst" for w in train_waves),
        "n_train_burst": sum(w.kind == "burst" for w in train_waves),
        "explore_iters": explore_iters,
        "mm_iters": mm_iters,
        "lam_final": lam_final,
        "w_cross": w_cross,
        "n_candidates": n_candidates,
        "beam_width": beam_width,
        "wall_s": round(wall_s, 1),
    }
    evaluate_and_save(exp_key, title, p1, env, sim, train_waves, heldout_20, meta)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--exp", choices=["baseline", "idea1", "idea2", "idea3a"], required=True)
    args = ap.parse_args()

    base_env = make_kdfw_18r_env(cell_nm=2.0)
    train_6, train_14, heldout_20 = build_common_splits(base_env)

    if args.exp == "baseline":
        env, sim, p1 = load_baseline_phase1()
        meta = {
            "exp_key": "exp00_baseline",
            "n_train_waves": len(p1.waves),
            "n_train_nom": sum(w.kind != "burst" for w in p1.waves),
            "n_train_burst": sum(w.kind == "burst" for w in p1.waves),
            "explore_iters": 10,
            "mm_iters": 12,
            "lam_final": 12.0,
            "w_cross": 40.0,
            "n_candidates": 56,
            "beam_width": 2,
            "wall_s": 391.9,
        }
        evaluate_and_save(
            "exp00_baseline",
            "Experiment 0: Baseline (6 waves, explore=10, w_cross=40)",
            p1,
            env,
            sim,
            p1.waves,
            heldout_20,
            meta,
        )
    elif args.exp == "idea1":
        run_phase1_exp(
            "exp01_more_waves_14",
            "Experiment 1 (Idea 1): More Training Waves (14 waves: 7 nominal + 7 burst)",
            train_14,
            heldout_20,
            explore_iters=10,
            mm_iters=8,
            min_batch_size=6,
            w_cross=40.0,
        )
    elif args.exp == "idea2":
        run_phase1_exp(
            "exp02_explore_iters_14",
            "Experiment 2 (Idea 2): Longer Stage 1 Exploration (explore_iters=14)",
            train_6,
            heldout_20,
            explore_iters=14,
            mm_iters=8,
            min_batch_size=4,
            w_cross=40.0,
        )
    elif args.exp == "idea3a":
        run_phase1_exp(
            "exp03_wcross_150",
            "Experiment 3a (Idea 3a): Higher Phase 1 Crossing Penalty (w_cross=150)",
            train_6,
            heldout_20,
            explore_iters=10,
            mm_iters=8,
            min_batch_size=4,
            w_cross=150.0,
        )


if __name__ == "__main__":
    main()
