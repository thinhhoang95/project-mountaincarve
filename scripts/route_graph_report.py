"""Evaluation and report for the route-graph extraction (the ``graph`` stage of
``run_route_graph_experiment.py``).

Compares the route-graph chart with the branch-list extraction (raw and deconflicted) and the
hand-designed chart on the training and held-out waves, checks the acceptance gates, and
writes ``expNN_<rung>.md``, ``summary_<rung>.json``, a chart figure and a monitor run.
Incomplete waves and off-chart interventions are reported separately from fuel, delay and
``J_ops`` (plan §3.2).
"""

from __future__ import annotations

import argparse
import dataclasses
import hashlib
import json
import math
import random
import time
from collections import Counter
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
from run_route_graph_experiment import _dump, _load, chart_config, prepare
from run_scaling_experiments import _eval_chart_on_waves, _fmt

from mountaincarve.chart.extract import ProcedureChart, _sample_nodes_xy
from mountaincarve.chart.graph import (
    RouteGraphConfig,
    build_route_graph,
    crossing_sites,
    extract_route_graph,
    overlap_breakdown,
    runway_tiers,
    structure_metrics,
    topology_signature,
)
from mountaincarve.chart.sequencer import build_hand_designed_merge_chart
from mountaincarve.monitor.recorder import RunRecorder

MAX_J_OPS_INCREASE = 0.10
N_SHUFFLES = 3


# ---------------------------------------------------------------------------
# Evaluation
# ---------------------------------------------------------------------------


def _chart_hash(chart: ProcedureChart) -> str:
    body = repr([(b.branch_id, b.nodes, b.alt_profile_ft, b.stretch) for b in chart.branches])
    return hashlib.sha1(body.encode()).hexdigest()[:10]


def _evaluate_set(chart: ProcedureChart, waves, env, sim, cfg) -> dict[str, Any]:
    res = _eval_chart_on_waves(chart, waves, env, sim, cfg)
    records = []
    for w, sol in zip(waves, res["sols"], strict=True):
        levers = Counter(
            (lv.stretch_kind if lv.kind == "stretch" else lv.kind)
            for lv in sol.assigned_levers.values()
        )
        records.append(
            {
                "wave_id": w.wave_id,
                "kind": w.kind,
                "n_flights": len(w.flights),
                "complete": bool(sol.chart_only_feasible),
                "fallback": bool(sol.feasible_with_fallback),
                "off_chart": int(sol.n_off_chart_interventions),
                "j_ops": float(sol.j_ops),
                "reasons": [str(r) for r in sol.feasibility.reasons[:3]],
                "levers": dict(levers),
                "branches": dict(Counter(sol.assigned_branches.values())),
            }
        )
    return {
        "summary": res["summary"],
        "records": records,
        "nom": (res["nom_ok"], res["nom_tot"]),
        "burst": (res["burst_ok"], res["burst_tot"]),
        "mean_j_ops": res["mean_j_ops"],
        "cross_per_wave": res["cross_per_wave"],
    }


def evaluate(chart: ProcedureChart, train, test, env, sim, cfg, cache: Path, rung: str) -> dict:
    """Chart-only replay of ``chart`` on both wave sets (cached by chart content)."""
    path = cache / f"eval_{rung}_{chart.name}_{_chart_hash(chart)}.pkl"
    if path.is_file():
        return _load(path)
    t0 = time.perf_counter()
    out = {
        "train": _evaluate_set(chart, train, env, sim, cfg),
        "test": _evaluate_set(chart, test, env, sim, cfg),
    }
    out["wall_s"] = time.perf_counter() - t0
    print(
        f"[eval] {chart.name}: train {out['train']['summary'].n_complete}/{len(train)}, "
        f"held-out {out['test']['summary'].n_complete}/{len(test)} in {out['wall_s']:.0f}s",
        flush=True,
    )
    _dump(out, path)
    return out


def paired_j_ops(new: list[dict], base: list[dict]) -> list[tuple[str, float, float, float]]:
    """``(wave, base J_ops, new J_ops, relative change)`` for waves both charts complete."""
    by = {r["wave_id"]: r for r in base}
    rows = []
    for r in new:
        b = by.get(r["wave_id"])
        if b is None or not (r["complete"] and b["complete"]):
            continue
        rows.append(
            (r["wave_id"], b["j_ops"], r["j_ops"], (r["j_ops"] - b["j_ops"]) / max(abs(b["j_ops"]), 1e-9))
        )
    return rows


def shuffled_phase1(p1, seed: int):
    """Same Phase 1 result with waves, flights and the feasible list in another order."""
    rng = random.Random(seed)
    waves = list(p1.waves)
    rng.shuffle(waves)
    waves = [
        dataclasses.replace(w, flights=tuple(rng.sample(list(w.flights), len(w.flights))))
        for w in waves
    ]
    feasible = list(p1.feasible_wave_ids)
    rng.shuffle(feasible)
    solutions = dict(rng.sample(list(p1.solutions.items()), len(p1.solutions)))
    return dataclasses.replace(
        p1, waves=tuple(waves), feasible_wave_ids=tuple(feasible), solutions=solutions
    )


def without_delay_elements(chart: ProcedureChart, name: str) -> ProcedureChart:
    out = dataclasses.replace(
        chart, name=name, branches=tuple(dataclasses.replace(b, stretch=()) for b in chart.branches)
    )
    return dataclasses.replace(out, graph=build_route_graph(out))


# ---------------------------------------------------------------------------
# Figure and monitor
# ---------------------------------------------------------------------------


def plot_charts(path: Path, p1, env, charts: list[tuple[str, ProcedureChart]]) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, axes = plt.subplots(1, len(charts), figsize=(8.5 * len(charts), 8.5), squeeze=False)
    for ax, (title, chart) in zip(axes[0], charts, strict=True):
        for wid in p1.feasible_wave_ids:
            for tr in p1.solutions[wid].trajectories.values():
                ax.plot(-tr.xyz[:, 1], tr.xyz[:, 0], color="0.82", lw=0.5, zorder=1)
        for b in chart.branches:
            for v in b.stretch:
                pts, _ = _sample_nodes_xy(v.nodes, 0.25)
                ax.plot(-pts[:, 1], pts[:, 0], color="tab:orange", lw=0.8, ls="--", zorder=2)
        for b in chart.branches:
            pts, _ = _sample_nodes_xy(b.nodes, 0.25)
            ax.plot(-pts[:, 1], pts[:, 0], color="tab:purple", lw=2.0, alpha=0.85, zorder=3)
        graph = chart.graph or build_route_graph(chart)
        colors = {"merge": "tab:red", "diverge": "tab:blue", "entry": "k"}
        for n in graph.nodes:
            ax.plot(-n.y_nm, n.x_nm, "o", ms=4.5, color=colors.get(n.role, "tab:purple"), zorder=4)
            if chart.graph is not None and n.role in ("merge", "diverge", "entry"):
                ax.annotate(n.ident, (-n.y_nm, n.x_nm), fontsize=7, xytext=(3, 3),
                            textcoords="offset points")
        for kz in env.keep_outs:
            poly = np.array((*kz.polygon_nm, kz.polygon_nm[0]))
            ax.plot(-poly[:, 1], poly[:, 0], "r:", lw=1)
        ax.set_aspect("equal")
        ax.set_xlim(-45, 45)
        ax.set_ylim(-45, 42)
        ax.set_xlabel("east (NM)")
        ax.set_ylabel("north (NM)")
        ax.set_title(title, fontsize=10)
    fig.suptitle(
        "grey: Phase 1 tracks; purple: charted routes; orange dashed: delay elements; "
        "blue: diverge fix; red: merge fix",
        fontsize=9,
    )
    fig.tight_layout()
    fig.savefig(path, dpi=110)
    plt.close(fig)


def log_monitor(mon_dir: Path, rung: str, p1, env, sim, charts: list[tuple[str, ProcedureChart]]) -> None:
    """Monitor run holding the final Phase 1 state (from the cache) and the charts."""
    with RunRecorder(mon_dir, name=f"{rung} route graph", sim=sim, meta={"rung": rung}) as rec:
        rec.on_run_start(p1.waves, env, SimpleNamespace(mm_iters=0), None, [])
        if p1.history:
            rec.on_iteration_end(p1.history[-1], p1.rho, p1.weights, p1.solutions)
        rec.on_run_end(p1)
        for label, chart in charts:
            rec.log_chart(chart, label)
        rec.set_status("done")


# ---------------------------------------------------------------------------
# Report
# ---------------------------------------------------------------------------


def _completion_cell(ev: dict, n: int) -> str:
    sm = ev["summary"]
    return (
        f"{sm.n_complete}/{n} ({ev['nom'][0]}/{ev['nom'][1]} N, {ev['burst'][0]}/{ev['burst'][1]} B)"
    )


def _mark(ok: bool) -> str:
    return "pass" if ok else "**FAIL**"


def build_graph_chart(rung: str, p1, env, sim, cfg, rg_cfg: RouteGraphConfig, cache: Path) -> dict:
    """Route-graph chart and its ablations (cached)."""
    gpath = cache / f"graph_{rung}.pkl"
    if gpath.is_file():
        return _load(gpath)

    def run(name: str, **over: Any) -> tuple[ProcedureChart, float]:
        t0 = time.perf_counter()
        chart = extract_route_graph(
            p1, env, sim, name=f"{rung}_{name}",
            config=dataclasses.replace(rg_cfg, **over), seq_config=cfg,
        )
        return chart, time.perf_counter() - t0

    ungated, w_ungated = run("graph_ungated", replay_gate=False)
    chart, w_chart = run("graph")
    rule, _ = run("graph_rule", delay_fit="rule")
    two_legs, _ = run("graph_two_legs", stretch_legs_per_entry=2)
    g = {"chart": chart, "ungated": ungated, "rule": rule, "two_legs": two_legs,
         "wall_ungated_s": w_ungated, "wall_s": w_chart}
    _dump(g, gpath)
    print(f"[graph] {rung}: {chart.branch_count} itineraries, {len(chart.graph.edges)} edges, "
          f"{chart.graph.edge_nm:.0f} NM in {w_chart:.0f}s", flush=True)
    return g


def run_graph_stage(rung: str, args: argparse.Namespace, repo: Path, out_dir: Path, cache: Path) -> dict:
    spec, env, sim, train, test = prepare(rung, args, repo)
    cfg = chart_config(args)
    p1 = _load(cache / f"phase1_{rung}.pkl")["phase1"]
    legacy = _load(cache / f"legacy_{rung}.pkl")
    rg_cfg = RouteGraphConfig()

    g = build_graph_chart(rung, p1, env, sim, cfg, rg_cfg, cache)
    chart: ProcedureChart = g["chart"]
    ungated: ProcedureChart = g["ungated"]
    base_only = without_delay_elements(chart, f"{rung}_graph_base_only")
    hand = build_hand_designed_merge_chart(train, env, name=f"{rung}_hand_baseline")

    # --- input-order invariance (ungated extraction: topology and delay geometry) -----------
    ref_geo, ref_named = topology_signature(ungated), topology_signature(ungated, names=True)
    shuffles = []
    for seed in range(1, N_SHUFFLES + 1):
        alt = extract_route_graph(
            shuffled_phase1(p1, seed), env, sim, name=ungated.name,
            config=dataclasses.replace(rg_cfg, replay_gate=False), seq_config=cfg,
        )
        shuffles.append(
            (seed, topology_signature(alt) == ref_geo, topology_signature(alt, names=True) == ref_named)
        )
    order_ok = all(geo and named for _, geo, named in shuffles)

    charts: list[tuple[str, str, ProcedureChart]] = [
        ("graph", "Route graph", chart),
        ("graph_rule", "Route graph, delay elements by the turn-on rule", g["rule"]),
        ("graph_two_legs", "Route graph, two stretch legs per entry fix", g["two_legs"]),
        ("graph_base", "Route graph, base routes only", base_only),
        ("legacy_dec", "Branch list (deconflicted)", legacy["deconflicted"]),
        ("legacy_raw", "Branch list (raw)", legacy["raw"]),
        ("hand", "Hand-designed", hand),
    ]
    evals = {key: evaluate(ch, train, test, env, sim, cfg, cache, rung) for key, _, ch in charts}
    metrics = {key: structure_metrics(ch) for key, _, ch in charts}
    metrics["graph_ungated"] = structure_metrics(ungated)
    sites = {key: crossing_sites(ch) for key, _, ch in charts}
    n_cross = {
        key: sum(1 for m in ch.validation if m.startswith("crossing_altitude:")) for key, _, ch in charts
    }

    # --- acceptance gates -----------------------------------------------------------------------
    ev_g, ev_l = evals["graph"], evals["legacy_dec"]
    done = lambda ev, part: {r["wave_id"] for r in ev[part]["records"] if r["complete"]}  # noqa: E731
    train_ok = done(ev_g, "train") >= done(ev_l, "train") and len(done(ev_g, "train")) == len(train)
    lost_ho = sorted(done(ev_l, "test") - done(ev_g, "test"))
    gained_ho = sorted(done(ev_g, "test") - done(ev_l, "test"))
    pair_tr = paired_j_ops(ev_g["train"]["records"], ev_l["train"]["records"])
    pair_ho = paired_j_ops(ev_g["test"]["records"], ev_l["test"]["records"])
    worst_tr = max((r[3] for r in pair_tr), default=math.nan)
    worst_ho = max((r[3] for r in pair_ho), default=math.nan)
    dup = metrics["graph"]["duplicate_runs"]
    gates = [
        ("Training completions kept", f"{len(train)}/{len(train)}",
         f"{len(done(ev_g, 'train'))}/{len(train)} (branch list {len(done(ev_l, 'train'))}/{len(train)})",
         train_ok),
        ("Held-out completions kept", "every wave the branch list completes",
         f"{len(done(ev_g, 'test'))}/{len(test)} (branch list {len(done(ev_l, 'test'))}/{len(test)}); "
         f"lost: {', '.join(lost_ho) or 'none'}; gained: {', '.join(gained_ho) or 'none'}",
         not lost_ho),
        ("Worst-wave `J_ops` increase, training", f"<= {MAX_J_OPS_INCREASE:.0%}",
         f"{worst_tr:+.1%} over {len(pair_tr)} paired waves", worst_tr <= MAX_J_OPS_INCREASE),
        ("Worst-wave `J_ops` increase, held-out", f"<= {MAX_J_OPS_INCREASE:.0%}",
         f"{worst_ho:+.1%} over {len(pair_ho)} paired waves", worst_ho <= MAX_J_OPS_INCREASE),
        ("Merge-eligible duplicate runs", "0", str(dup), dup == 0),
        ("Same graph for shuffled input order", f"{N_SHUFFLES}/{N_SHUFFLES} shuffles",
         f"{sum(1 for _, a, b in shuffles if a and b)}/{N_SHUFFLES} identical "
         "(geometry, fix names, altitude windows and delay geometry, before the training replay)",
         order_ok),
    ]

    # --- figure and monitor --------------------------------------------------------------------
    fig_name = f"fig_{rung}_charts.png"
    plot_charts(
        out_dir / fig_name, p1, env,
        [(f"Branch list (deconflicted): {legacy['deconflicted'].branch_count} branches", legacy["deconflicted"]),
         (f"Route graph, delay elements by the turn-on rule: {metrics['graph_rule']['delay_elements']} "
          "delay elements", g["rule"]),
         (f"Route graph, delay elements fitted to Phase 1: {chart.branch_count} itineraries on "
          f"{len(chart.graph.edges)} edges, {metrics['graph']['delay_elements']} delay elements", chart)],
    )
    try:
        log_monitor(out_dir / "monitor" / rung, rung, p1, env, sim,
                    [("branch_list_deconflicted", legacy["deconflicted"]), ("route_graph", chart)])
        monitor_note = f"`monitor/{rung}/` (final Phase 1 state replayed from the cache, plus both charts)"
    except Exception as exc:  # noqa: BLE001 - the monitor is a convenience, never fail the report
        monitor_note = f"not written ({exc!r})"

    # --- report ----------------------------------------------------------------------------------
    graph = chart.graph
    train_flows = Counter(env.stream_key(f.entry_fix, f.runway) for w in train for f in w.flights)
    test_flows = Counter(env.stream_key(f.entry_fix, f.runway) for w in test for f in w.flights)
    L: list[str] = [
        f"# Experiment 1: {spec.label} - route-graph extraction against the branch-list extraction",
        "",
        f"- **Runways**: {', '.join(spec.runways)}; entry fixes: "
        f"{', '.join(sorted({f.entry_fix for w in train for f in w.flights}))}.",
        f"- **Waves**: {len(train)} training ({args.n_train_nom} nominal + {args.n_train_burst} burst), "
        f"{len(test)} disjoint held-out ({args.n_test_nom} nominal + {args.n_test_burst} burst).",
        f"- **Phase 1** (shared by every extraction): feasible {len(p1.feasible_wave_ids)}/{len(train)}, "
        f"MM status `{p1.mm_status}`; settings as in `run_scaling_experiments.py` "
        f"(explore_iters={args.explore_iters}, mm_iters={args.mm_iters}, lam_final={args.lam_final}, "
        f"seed={args.seed}).",
        f"- **Chart sequencer**: turn-in at node, beam 2, entry capture {args.entry_capture_nm:g} NM; the "
        "route graph also offers its delay elements as `stretch` levers.",
        f"- **Extraction wall time**: route graph {g['wall_ungated_s']:.0f} s without the training replay, "
        f"{g['wall_s']:.0f} s with it; branch list {legacy['wall_s']:.0f} s.",
        "- **Delay elements**: the route graph charts, per entry fix, one stretch leg aimed at where "
        "the delayed Phase 1 tracks left their direct route (`delay_fit=\"evidence\"`); the turn-on "
        "rule's trombone or dogleg is published behind it only where a training wave is incomplete "
        "without it.",
        "- **Ablations**: `delay elements by the turn-on rule` charts a trombone or a dogleg from the "
        "turn-on angle alone (`delay_fit=\"rule\"`); `two stretch legs per entry fix` also charts "
        "the second direction of the Phase 1 delay (`stretch_legs_per_entry=2`); `base routes only` "
        "strips every delay element.",
        f"- **Figure**: `{fig_name}`. **Monitor**: {monitor_note}.",
        "",
        "## 1. Acceptance gates",
        "",
        "Baseline for the paired gates: the deconflicted branch-list chart extracted from the same "
        "Phase 1 result.",
        "",
        "| Gate | Target | Result | Verdict |",
        "| :--- | :--- | :--- | :---: |",
    ]
    for gname, target, result, ok in gates:
        L.append(f"| {gname} | {target} | {result} | {_mark(ok)} |")

    L += [
        "",
        "## 2. Incomplete waves and off-chart interventions (reported separately)",
        "",
        "| Chart | Training complete | Training off-chart flights | Held-out complete | "
        "Held-out incomplete | Held-out off-chart flights |",
        "| :--- | :---: | :---: | :---: | :---: | :---: |",
    ]
    for key, label, _ in charts:
        tr, ho = evals[key]["train"], evals[key]["test"]
        L.append(
            f"| {label} | {_completion_cell(tr, len(train))} | {tr['summary'].n_off_chart_flights} "
            f"| {_completion_cell(ho, len(test))} | {ho['summary'].n_incomplete} "
            f"| {ho['summary'].n_off_chart_flights} |"
        )
    for key, label, _ in charts:
        bad = [(part, r) for part in ("train", "test") for r in evals[key][part]["records"] if not r["complete"]]
        if not bad:
            continue
        L += ["", f"Incomplete on **{label}**:", ""]
        for part, r in bad:
            where = "training" if part == "train" else "held-out"
            L.append(f"- `{r['wave_id']}` ({where}, {r['kind']}): {'; '.join(r['reasons']) or 'no reason recorded'}")

    L += [
        "",
        "## 3. Structure",
        "",
        "Edge length counts every distinct leg once. Distinct length at a tolerance drops track "
        "that runs within that distance and 25 deg of track already counted, so the gap to edge "
        "length is the residual overlap. Merge-eligible duplicates are pairs of runs that stay "
        f"inside the hysteresis band ({rg_cfg.match_start_nm:g} NM / {rg_cfg.match_start_deg:g} deg to "
        f"start, {rg_cfg.match_keep_nm:g} NM / {rg_cfg.match_keep_deg:g} deg to continue) for at least "
        f"{rg_cfg.match_min_run_nm:g} NM without being one shared leg.",
        "",
        "| Chart | Itineraries | Itinerary NM | Edges | Edge NM | Distinct NM @1 | @2 | @3 | "
        "Residual overlap NM @1 / @2 / @3 | Shared fixes | Merge-eligible duplicates | "
        "Delay elements | Delay-element NM |",
        "| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |",
    ]
    for key, label, _ in charts:
        m = metrics[key]
        d = m["distinct_nm"]
        L.append(
            f"| {label} | {m['branches']} | {m['itinerary_nm']:.0f} | {m['edges']} | {m['edge_nm']:.0f} "
            f"| {d[1.0]:.0f} | {d[2.0]:.0f} | {d[3.0]:.0f} "
            f"| {m['edge_nm'] - d[1.0]:.0f} / {m['edge_nm'] - d[2.0]:.0f} / {m['edge_nm'] - d[3.0]:.0f} "
            f"| {m['shared_fixes']} | {m['duplicate_runs']} | {m['delay_elements']} | {m['delay_nm']:.0f} |"
        )
    L += [
        "",
        "Residual overlap at 2 NM by part of the route (overlap NM of total NM). `runway` is the "
        "turn-on arc and final, which stay with their runway; `connector` is the track between the "
        "first leg and the tangent point; `entry` is the first leg from the gate:",
        "",
        "| Chart | Entry | Connector | Runway |",
        "| :--- | :---: | :---: | :---: |",
    ]
    for _key, label, ch in charts:
        ob = overlap_breakdown(ch)
        L.append(
            f"| {label} | " + " | ".join(f"{ob[k][0]:.0f} of {ob[k][1]:.0f}" for k in ("entry", "connector", "runway")) + " |"
        )
    mu = metrics["graph_ungated"]
    L += [
        "",
        f"Without the training replay the route graph carries {mu['delay_elements']} delay elements "
        f"({mu['delay_nm']:.0f} NM of delay geometry); the published chart has "
        f"{metrics['graph']['delay_elements']} ({metrics['graph']['delay_nm']:.0f} NM), the "
        f"difference being what the training replay added. Delay-element NM counts track farther "
        "than 1 NM from the base routes and from delay geometry already counted.",
        "",
        "### Coverage",
        "",
        "| Stream | Training flights | Held-out flights | Branch-list branches | Route-graph itineraries |",
        "| :--- | :---: | :---: | :---: | :---: |",
    ]
    all_keys = sorted(
        set(train_flows) | set(test_flows) | {env.stream_key(b.entry_fix, b.runway) for b in chart.branches}
    )
    for k in all_keys:
        n_l = sum(1 for b in legacy["deconflicted"].branches if env.stream_key(b.entry_fix, b.runway) == k)
        n_g = sum(1 for b in chart.branches if env.stream_key(b.entry_fix, b.runway) == k)
        L.append(f"| `{k}` | {train_flows.get(k, 0)} | {test_flows.get(k, 0)} | {n_l} | {n_g} |")
    notes = [
        m for m in chart.validation
        if m.startswith(("coverage:", "base_route:", "duplicate_parallel:", "turn_on_tier:", "stretch_leg:"))
    ]
    L += ["", f"Training flights no gate captures: {len(chart.unassigned)}."]
    if notes:
        L += ["", "Extraction notes:", ""] + [f"- {m}" for m in notes]

    L += [
        "",
        "### Itineraries (ordered fixes)",
        "",
        "| Itinerary | Training flights | Length NM | Fixes |",
        "| :--- | :---: | :---: | :--- |",
    ]
    for it in graph.itineraries:
        L.append(
            f"| `{it.itinerary_id}` | {it.support_count} | {it.length_nm:.1f} | {' > '.join(it.node_ids)} |"
        )
    L += [
        "",
        "### Turn-on altitude tiers",
        "",
        "Windows sit on the runway-locked tail of every route (tangent fix to JOIN): a ceiling for "
        f"the low tier ({rg_cfg.tier_join_ceiling_ft:.0f} ft at JOIN, rising "
        f"{rg_cfg.tier_slope_ft_per_nm:.0f} ft per NM of track before it) and a floor "
        f"{env.vertical_sep_ft + rg_cfg.tier_margin_ft:.0f} ft above that ceiling for the high tier. "
        "A route whose extremal entries (9,000 ft and 15,000 ft) cannot fly the full window keeps "
        "it upstream of JOIN only, or drops it; those routes are listed under the extraction notes.",
        "",
        "| Runway | Tier | Window at JOIN |",
        "| :--- | :---: | :--- |",
    ]
    tiers = runway_tiers(env)
    for r in spec.runways:
        joins = [b.nodes[-2] for b in chart.branches if b.runway == r]
        lo = [j.alt_max_ft for j in joins if j.alt_max_ft is not None]
        hi = [j.alt_min_ft for j in joins if j.alt_min_ft is not None]
        n_full = len(lo) + len(hi)
        window = (f"at or above {hi[0]:.0f} ft" if hi else f"at or below {lo[0]:.0f} ft" if lo else "none")
        L.append(f"| {r} | {'high' if tiers.get(r) else 'low'} | {window} "
                 f"({n_full} of {len(joins)} itineraries) |")
    L += [
        "",
        "### Delay elements",
        "",
        "| Element | Kind | Variants | Max extra track NM |",
        "| :--- | :---: | :---: | :---: |",
    ]
    for el in graph.delay_elements:
        L.append(f"| `{el.element_id}` | {el.kind} | {el.n_variants} | {el.max_extra_nm:.1f} |")
    if not graph.delay_elements:
        L.append("| none | | | |")
    if chart.pruning_log:
        L += ["", "Training-replay decisions on the published chart:", ""]
        for pr in chart.pruning_log:
            L.append(f"- `{pr.branch_id}`: {pr.reason}")
    else:
        L += ["", "The training replay left every wave complete, so nothing was added."]

    for part, title, n in (("train", "training", len(train)), ("test", "held-out", len(test))):
        L += [
            "",
            f"## {4 if part == 'train' else 5}. Operational quality on the {title} waves "
            "(completed waves only)",
            "",
            "| Chart | Complete | Mean fuel/wave kg | Mean fuel/flight kg | Mean delay s | P95 delay s | "
            "Mean `J_ops` | Co-altitude crossings/wave |",
            "| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |",
        ]
        for key, label, _ in charts:
            ev = evals[key][part]
            sm = ev["summary"]
            L.append(
                f"| {label} | {sm.n_complete}/{n} | {_fmt(sm.mean_fuel_kg)} "
                f"| {_fmt(sm.mean_fuel_per_flight_kg)} | {_fmt(sm.mean_delay_s)} | {_fmt(sm.p95_delay_s)} "
                f"| {_fmt(ev['mean_j_ops'])} | {_fmt(ev['cross_per_wave'])} |"
            )
        L += [
            "",
            "Each row averages over the waves that chart completes, so rows with different "
            "completion are not directly comparable; the paired table below is.",
            "",
            f"Paired `J_ops`, route graph against branch list (deconflicted), {title}:",
            "",
            "| Wave | Branch list | Route graph | Change |",
            "| :--- | :---: | :---: | :---: |",
        ]
        rows = pair_tr if part == "train" else pair_ho
        for wid, b, a, rel in rows:
            L.append(f"| `{wid}` | {b:.1f} | {a:.1f} | {rel:+.1%} |")
        if rows:
            tot_b, tot_a = sum(r[1] for r in rows), sum(r[2] for r in rows)
            L.append(f"| **sum of {len(rows)} paired waves** | {tot_b:.1f} | {tot_a:.1f} | {(tot_a - tot_b) / tot_b:+.1%} |")

    lever_tot: Counter[str] = Counter()
    for part in ("train", "test"):
        for r in ev_g[part]["records"]:
            if r["complete"]:
                lever_tot.update(r["levers"])
    L += [
        "",
        "## 6. Levers flown on the route graph (completed waves, both sets)",
        "",
        "| Lever | Flights |",
        "| :--- | :---: |",
    ]
    for kind, n in sorted(lever_tot.items(), key=lambda kv: (-kv[1], kv[0])):
        L.append(f"| {kind} | {n} |")

    L += [
        "",
        "## 7. Static crossing-altitude findings",
        "",
        "The validator reports every pair of itineraries whose paths cross with less than "
        f"{env.vertical_sep_ft:.0f} ft between their nominal profiles. Shared edges make one physical "
        "crossing appear once per pair of itineraries, so sites (findings within 1 NM) are counted "
        "too. Replay separation between flights is enforced by the sequencer regardless.",
        "",
        "| Chart | Findings | Distinct sites |",
        "| :--- | :---: | :---: |",
    ]
    for key, label, _ in charts:
        L.append(f"| {label} | {n_cross[key]} | {len(sites[key])} |")
    L += [
        "",
        "Route-graph sites (x north, y west of the 36L final approach fix, NM; findings):",
        "",
    ]
    L += [f"- ({x:.1f}, {y:.1f}): {n}" for x, y, n in sites["graph"]] or ["- none"]
    L += [
        "",
        "The route graph separates the turn-ons by tier only. It has no per-crossing "
        "deconfliction: `deconflict_crossing_altitudes` edits one branch at a time and would split "
        "shared edges, so it was not applied. The remaining sites are crossings between two "
        "low-tier runways and between delay elements and inbound trunks.",
        "",
        "## 8. Input-order invariance",
        "",
        "The extraction (before the training replay) was repeated with the waves, the flights inside each "
        "wave, the feasible-wave list and the solution map shuffled.",
        "",
        "| Shuffle seed | Same geometry and delay geometry | Same fix names |",
        "| :---: | :---: | :---: |",
    ]
    L += [f"| {seed} | {'yes' if geo else 'NO'} | {'yes' if named else 'NO'} |" for seed, geo, named in shuffles]

    report = f"exp01_{rung}_route_graph.md"
    (out_dir / report).write_text("\n".join(L) + "\n", encoding="utf-8")
    summary = {
        "rung": rung,
        "report": report,
        "gates": [{"gate": a, "target": b, "result": c, "pass": bool(d)} for a, b, c, d in gates],
        "structure": {k: {**v, "distinct_nm": {str(t): d for t, d in v["distinct_nm"].items()}}
                      for k, v in metrics.items()},
        "crossing_findings": n_cross,
        "crossing_sites": {k: len(v) for k, v in sites.items()},
        "completion": {
            key: {part: [r["wave_id"] for r in evals[key][part]["records"] if r["complete"]]
                  for part in ("train", "test")}
            for key, _, _ in charts
        },
        "paired_j_ops": {"train": pair_tr, "test": pair_ho},
    }
    (out_dir / f"summary_{rung}.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(f"[report] {out_dir / report}", flush=True)
    for gname, _target, result, ok in gates:
        print(f"  {'PASS' if ok else 'FAIL'}  {gname}: {result}", flush=True)
    return summary
