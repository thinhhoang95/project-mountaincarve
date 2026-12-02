"""Re-evaluate refined Phase 2 altitude-window deconfliction across all saved ablation runs
and generate the master comparative README.md catalog.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace

OUT_DIR = Path(__file__).resolve().parent
REPO = OUT_DIR.parents[1]
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(OUT_DIR))

from measure_route_shaping import Audit, decode_chain  # noqa: E402
from mountaincarve.adsb.waves import make_kdfw_18r_env  # noqa: E402
from mountaincarve.chart.extract import deconflict_crossing_altitudes, extract_chart  # noqa: E402
from mountaincarve.env import FeasibilityReport, wave_occupancy, wave_ops_cost  # noqa: E402
from mountaincarve.inner.sequencer import WaveSolution  # noqa: E402
from mountaincarve.inner.simulator import StrangetideSimulator  # noqa: E402
from run_ablation import (  # noqa: E402
    build_common_splits,
    eval_chart_on_waves,
    summarize_chart,
    write_exp_markdown,
)


def load_monitor_p1(mon_dir: Path):
    from mountaincarve.adsb.waves import build_waves_from_adsb, load_all_demand, select_benchmark_waves
    from mountaincarve.adsb.airports import KDFW

    snaps = sorted((mon_dir / "snapshots").glob("iter_*.json"))
    last = json.loads(snaps[-1].read_text(encoding="utf8"))
    env = make_kdfw_18r_env(cell_nm=2.0)
    sim = StrangetideSimulator(env)
    df = load_all_demand(REPO / "data" / "adsb" / "KDFW" / "demand")
    w40 = build_waves_from_adsb(df, KDFW, "18R", env.frame, max_waves=40, max_flights=6)
    n_w = len(last["waves"])
    waves = select_benchmark_waves(w40, n_nominal=n_w // 2, n_burst=n_w // 2)
    waves_by_id = {w.wave_id: w for w in waves}

    trajs = {}
    rho = env.grid.zeros()
    for wid, w in waves_by_id.items():
        row = last["waves"][wid]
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
    p1 = SimpleNamespace(
        waves=list(waves_by_id.values()),
        feasible_wave_ids=list(trajs),
        excluded_wave_ids=[],
        solutions=trajs,
        rho=rho / len(trajs),
    )
    return env, sim, p1


def main() -> None:
    eval_env = make_kdfw_18r_env(cell_nm=2.0)
    eval_sim = StrangetideSimulator(eval_env)
    _, _, heldout_20 = build_common_splits(eval_env)

    # Re-evaluate refined Phase 2 deconfliction on exp01, exp02, exp03 (exp00 already updated)
    targets = [
        ("exp01_more_waves_14", "Experiment 1 (Idea 1): More Training Waves (14 waves: 7 nominal + 7 burst)"),
        ("exp02_explore_iters_14", "Experiment 2 (Idea 2): Longer Stage 1 Exploration (explore_iters=14)"),
        ("exp03_wcross_150", "Experiment 3a (Idea 3a): Higher Phase 1 Crossing Penalty (w_cross=150)"),
    ]
    for exp_key, title in targets:
        jpath = OUT_DIR / f"{exp_key}.json"
        data = json.loads(jpath.read_text(encoding="utf8"))
        mon_dir = OUT_DIR / "monitor" / exp_key
        env, sim, p1 = load_monitor_p1(mon_dir)
        chart_raw = extract_chart(p1, env, sim, replay_prune=True, turn_in_mode="turn_in_node")
        chart_dec = deconflict_crossing_altitudes(chart_raw, env)
        data["deconflicted"] = {
            "chart": summarize_chart(chart_dec),
            "in_sample": eval_chart_on_waves(chart_dec, p1.waves, eval_env, eval_sim),
            "heldout_20": eval_chart_on_waves(chart_dec, heldout_20, eval_env, eval_sim),
        }
        jpath.write_text(json.dumps(data, indent=2), encoding="utf8")
        write_exp_markdown(OUT_DIR / f"{exp_key}.md", title, data)
        dec = data["deconflicted"]
        print(
            f"[{exp_key}] DEC-v2: cross={dec['chart']['crossing_findings']} "
            f"in={dec['in_sample']['n_complete']}/{dec['in_sample']['n_total']} "
            f"ho20={dec['heldout_20']['n_complete']}/20 "
            f"(nom {dec['heldout_20']['nom_complete']}/10, burst {dec['heldout_20']['burst_complete']}/10)"
        )

    # Build master README.md catalog
    exps = [
        ("Baseline (6w, exp=10, w_cross=40)", "exp00_baseline"),
        ("Idea 1: More waves (14w: 7N+7B)", "exp01_more_waves_14"),
        ("Idea 2: Longer explore (exp=14)", "exp02_explore_iters_14"),
        ("Idea 3a: Higher w_cross (150)", "exp03_wcross_150"),
    ]
    loaded = [(label, key, json.loads((OUT_DIR / f"{key}.json").read_text(encoding="utf8"))) for label, key, _ in [(l, k, None) for l, k in exps]]

    lines = [
        "# Three Improvement Ideas Ablation (KDFW 18R, 2026-12-01)",
        "",
        "Controlled single-factor ablation against the `2026-11-30_1726_intercept_reuse_56x22_priced` baseline.",
        "Every experiment is evaluated on the **exact same 20-wave disjoint held-out test set** (10 nominal + 10 burst; zero overlap with any 6-wave or 14-wave training set),",
        "both before (**Raw**) and after (**Deconflicted**, Idea 3b) Phase 2 altitude-window deconfliction.",
        "Incomplete/infeasible waves and off-chart interventions are reported separately from fuel, delay, and `J_ops` metrics.",
        "",
        "## 1. Completion, Chart Structure & Validation (Raw Merge-Tree)",
        "",
        "| Experiment | Report | Wall (s) | P1 Feas | Branches (Singletons / Unassigned) | Crossing Findings | In-sample Complete (Off-chart) | Held-out 20 Complete (Nom / Burst, Off-chart) |",
        "| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: |",
    ]
    for label, key, d in loaded:
        ch = d["raw"]["chart"]
        ins = d["raw"]["in_sample"]
        ho = d["raw"]["heldout_20"]
        lines.append(
            f"| {label} | [{key}.md]({key}.md) | {d['wall_s']} | {d['p1_feasible']}/{d['n_train_waves']} "
            f"| {ch['branch_count']} ({ch['singletons']} / {ch['unassigned']}) | {ch['crossing_findings']} "
            f"| {ins['n_complete']}/{ins['n_total']} ({ins['off_chart_interventions']}) "
            f"| **{ho['n_complete']}/20** ({ho['nom_complete']}/10 N, {ho['burst_complete']}/10 B, {ho['off_chart_interventions']} off) |"
        )

    lines += [
        "",
        "## 2. Operational Quality on Held-Out 20 (Completed Waves Only, Raw)",
        "",
        "| Experiment | Completed Waves | Mean Fuel (kg) | Mean Delay (s) | Mean `J_ops` | In-Wave Crossings (Total / Per Wave) |",
        "| :--- | :---: | :---: | :---: | :---: | :---: |",
    ]
    for label, _, d in loaded:
        ho = d["raw"]["heldout_20"]
        per_w = ho["total_in_wave_crossings"] / max(1, ho["n_complete"])
        lines.append(
            f"| {label} | {ho['n_complete']}/20 | {ho['mean_fuel_kg']} | {ho['mean_delay_s']} "
            f"| {ho['mean_j_ops']} | {ho['total_in_wave_crossings']} ({per_w:.1f}/w) |"
        )

    lines += [
        "",
        "## 3. Effect of Phase 2 Altitude-Window Deconfliction (Idea 3b)",
        "",
        "| Experiment | Crossing Findings (Raw -> Dec) | Alt-Constrained Waypoints | In-sample Complete (Raw -> Dec) | Held-out 20 Complete (Raw -> Dec) | Held-out Mean `J_ops` (Raw -> Dec) | Held-out Crossings/Wave (Raw -> Dec) |",
        "| :--- | :---: | :---: | :---: | :---: | :---: | :---: |",
    ]
    for label, _, d in loaded:
        rc, dc = d["raw"]["chart"], d["deconflicted"]["chart"]
        ri, di = d["raw"]["in_sample"], d["deconflicted"]["in_sample"]
        rh, dh = d["raw"]["heldout_20"], d["deconflicted"]["heldout_20"]
        r_cw = rh["total_in_wave_crossings"] / max(1, rh["n_complete"])
        d_cw = dh["total_in_wave_crossings"] / max(1, dh["n_complete"])
        lines.append(
            f"| {label} | {rc['crossing_findings']} -> **{dc['crossing_findings']}** | {dc['constrained_nodes']} "
            f"| {ri['n_complete']}/{ri['n_total']} -> {di['n_complete']}/{di['n_total']} "
            f"| {rh['n_complete']}/20 -> **{dh['n_complete']}/20** "
            f"| {rh['mean_j_ops']} -> {dh['mean_j_ops']} "
            f"| {r_cw:.1f} -> {d_cw:.1f} |"
        )

    (OUT_DIR / "README.md").write_text("\n".join(lines) + "\n", encoding="utf8")
    print("Wrote", OUT_DIR / "README.md")


if __name__ == "__main__":
    main()
