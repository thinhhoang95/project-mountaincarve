"""Verify exact_objective_pass on the 64-combo archive, extract the mixed chart,
audit objective vs geometry across all 64 feasible portfolios, and run Phase 1 with
the new per-wave archive + exact-objective pass.
"""
from __future__ import annotations

import itertools
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np

repo = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(repo / "scripts"))
from measure_route_shaping import Audit, decode_chain
from mountaincarve.chart.extract import extract_chart
from mountaincarve.chart.sequencer import ChartSequencerConfig, solve_wave_on_chart
from mountaincarve.env import FeasibilityReport, wave_occupancy, wave_ops_cost
from mountaincarve.inner.sequencer import WaveSolution
from mountaincarve.outer.phase1 import exact_objective_pass
from mountaincarve.penalty import PenaltyParams, penalty_value

out_dir = Path(__file__).resolve().parent
ablation = repo / "output" / "2026-11-29_2348_lambda_ablation"
zero = Audit(ablation / "zero")
priced = Audit(ablation / "priced")
env = priced.env
sim = priced.sim
wids = sorted(priced.cohort & zero.cohort)
waves = [priced.waves[wid] for wid in wids]
params = PenaltyParams(lam=12.0, alpha=0.5, eps=0.05)


def rebuild_solution(audit: Audit, wid: str) -> WaveSolution:
    w = audit.waves[wid]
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
    return WaveSolution(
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


z_sols = {wid: rebuild_solution(zero, wid) for wid in wids}
p_sols = {wid: rebuild_solution(priced, wid) for wid in wids}


def score_portfolio(sols: dict[str, WaveSolution]) -> dict[str, float]:
    rho = sum(sols[wid].drho for wid in wids) / len(wids)
    mean_j = float(np.mean([sols[wid].j_ops for wid in wids]))
    pen = penalty_value(rho, params, None)
    pen_zero = penalty_value(env.grid.zeros(), params, None)
    # Upstream concentration (excluding final box x >= -4.5, |y| <= 1.0)
    xc = env.grid.x0 + (np.arange(env.grid.nx) + 0.5) * env.grid.cell_nm
    yc = env.grid.y0 + (np.arange(env.grid.ny) + 0.5) * env.grid.cell_nm
    mask = ~((xc[None, :] >= -4.5) & (np.abs(yc[:, None]) <= 1.0))
    up = rho[:, mask]
    occ = float(np.sum(up > 0))
    s = up[up > 0]
    p = s / np.sum(s)
    eff = float(np.exp(-np.sum(p * np.log(p))))
    # Same-stream pairwise lateral distance at 64 normalized upstream stations
    by_fix: dict[str, list[np.ndarray]] = {}
    fuels, delays = [], []
    for wid in wids:
        w = priced.waves[wid]
        noms = sim.get_wave_nominals(w)
        for f in w.flights:
            tr = sols[wid].trajectories[f.flight_id]
            fuels.append(tr.fuel_kg)
            delays.append(max(0.0, tr.faf_time_s - noms[f.flight_id].t_nom_s))
            xy = tr.xyz[:, :2]
            keep = ~((xy[:, 0] >= -4.5) & (np.abs(xy[:, 1]) <= 1.0))
            pts = xy[keep] if np.any(keep) else xy
            d = np.diff(pts, axis=0)
            cum = np.r_[0.0, np.cumsum(np.hypot(d[:, 0], d[:, 1]))]
            g = np.linspace(0.0, max(cum[-1], 1e-6), 64)
            res = np.column_stack([np.interp(g, cum, pts[:, 0]), np.interp(g, cum, pts[:, 1])])
            by_fix.setdefault(f.entry_fix, []).append(res)

    def pair_dist(arrs: list[np.ndarray]) -> float:
        ds = [
            float(np.mean(np.hypot(a[:, 0] - b[:, 0], a[:, 1] - b[:, 1])))
            for i, a in enumerate(arrs)
            for b in arrs[i + 1 :]
        ]
        return float(np.mean(ds)) if ds else 0.0

    d_nw = pair_dist(by_fix["NW"])
    d_sw = pair_dist(by_fix["SW"])
    n_nw = len(by_fix["NW"]) * (len(by_fix["NW"]) - 1) / 2
    n_sw = len(by_fix["SW"]) * (len(by_fix["SW"]) - 1) / 2
    d_pool = (n_nw * d_nw + n_sw * d_sw) / (n_nw + n_sw)
    return {
        "objective": mean_j + pen,
        "mean_j_ops": mean_j,
        "penalty_excess": pen - pen_zero,
        "occupied_cells": occ,
        "effective_cells": eff,
        "distance_NW_nm": d_nw,
        "distance_SW_nm": d_sw,
        "distance_pooled_nm": d_pool,
        "fuel_mean_kg": float(np.mean(fuels)),
        "delay_mean_s": float(np.mean(delays)),
    }


# 1. Test exact_objective_pass starting from priced incumbent with archive = {zero, priced}
accepted = dict(p_sols)
archive = {wid: [p_sols[wid], z_sols[wid]] for wid in wids}
rho_pass, n_upd, upd_wids = exact_objective_pass(waves, accepted, archive, params, None)
pass_metrics = score_portfolio(accepted)
p_metrics = score_portfolio(p_sols)
z_metrics = score_portfolio(z_sols)

# 2. Score all 64 combinations
rows = []
for bits in itertools.product((0, 1), repeat=len(wids)):
    combo = {wid: (p_sols[wid] if b else z_sols[wid]) for wid, b in zip(wids, bits)}
    m = score_portfolio(combo)
    m["n_priced"] = sum(bits)
    m["bits"] = "".join(str(b) for b in bits)
    rows.append(m)
rows.sort(key=lambda r: r["objective"])
best_row = rows[0]

# Correlations across all 64 portfolios
obj_arr = np.array([r["objective"] for r in rows])


def corr(key: str) -> tuple[float, float]:
    v = np.array([r[key] for r in rows])
    pearson = float(np.corrcoef(obj_arr, v)[0, 1])
    rx = np.argsort(np.argsort(obj_arr)).astype(float)
    ry = np.argsort(np.argsort(v)).astype(float)
    spearman = float(np.corrcoef(rx, ry)[0, 1])
    return pearson, spearman


# 3. Extract and replay chart on the exact-objective-pass mixed portfolio
res_mixed = SimpleNamespace(
    waves=waves,
    feasible_wave_ids=wids,
    solutions=accepted,
    rho=rho_pass,
)
chart = extract_chart(res_mixed, env, sim, replay_prune=True)
replay_rows = []
for w in waves:
    r = solve_wave_on_chart(w, chart, env, sim, config=ChartSequencerConfig(beam_width=2))
    replay_rows.append((w.wave_id, r.chart_only_feasible, r.n_off_chart_interventions, "; ".join(r.feasibility.reasons)))

lines = [
    "# Experiment 1: Archive Exact-Objective Pass, Mixed Chart Replay, and Objective-Geometry Audit",
    "",
    "## 1. Exact-objective coordinate pass regression benchmark",
    "",
    f"- Priced arm objective: **{p_metrics['objective']:.5f}** (mean J_ops={p_metrics['mean_j_ops']:.2f}, penalty_excess={p_metrics['penalty_excess']:.2f})",
    f"- Zero-price arm objective: **{z_metrics['objective']:.5f}** (mean J_ops={z_metrics['mean_j_ops']:.2f}, penalty_excess={z_metrics['penalty_excess']:.2f})",
    f"- Global best of all 64 combinations: **{best_row['objective']:.5f}** (bits={best_row['bits']}, n_priced={best_row['n_priced']})",
    f"- `exact_objective_pass` from priced incumbent: **{pass_metrics['objective']:.5f}** ({n_upd} updates: {', '.join(upd_wids)})",
    f"- Matches global 64-combo optimum: **{abs(pass_metrics['objective'] - best_row['objective']) < 1e-6}**",
    "",
    "## 2. Mixed-portfolio chart extraction and replay",
    "",
    f"- Extracted branches: **{chart.branch_count}** ({', '.join(f'{b.branch_id}(sup={b.support_count})' for b in chart.branches)})",
    f"- Unassigned source flights: **{len(chart.unassigned)}**",
    f"- Chart-only complete waves: **{sum(1 for _, ok, _, _ in replay_rows if ok)}/{len(replay_rows)}**, off-chart interventions: **{sum(oc for _, _, oc, _ in replay_rows)}**",
    "",
    "| Wave | Complete | Off-chart | Failure |",
    "| :--- | :---: | :---: | :--- |",
]
for wid, ok, oc, why in replay_rows:
    lines.append(f"| {wid} | {ok} | {oc} | {why} |")

lines += [
    "",
    "### Validation findings on mixed chart",
    "",
    *[f"- {m}" for m in chart.validation],
    "",
    "## 3. Objective vs. geometry across all 64 feasible portfolios",
    "",
    "Positive correlation means **lower objective -> lower metric** (aligned when lower metric is better).",
    "",
    "| Metric | Zero arm | Priced arm | Best mixed (52,649.36) | Pearson r (vs obj) | Spearman rho (vs obj) |",
    "| :--- | ---: | ---: | ---: | ---: | ---: |",
]
for key in (
    "mean_j_ops",
    "penalty_excess",
    "occupied_cells",
    "effective_cells",
    "distance_NW_nm",
    "distance_SW_nm",
    "distance_pooled_nm",
    "fuel_mean_kg",
    "delay_mean_s",
):
    pr, sr = corr(key)
    lines.append(
        f"| {key} | {z_metrics[key]:.3f} | {p_metrics[key]:.3f} | {pass_metrics[key]:.3f} | {pr:+.3f} | {sr:+.3f} |"
    )

(out_dir / "exp01_archive_objective_audit.md").write_text("\n".join(lines) + "\n", encoding="utf8")
print("\n".join(lines))
