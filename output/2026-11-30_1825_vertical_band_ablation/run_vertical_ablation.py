"""Matched vertical-band ablation: 9-band 3D vs 2-band Binary (Low/High) vs 1-band Pure 2D.

Keeps identical waves (6 training + 11 held-out unseen), identical 4D separation & keep-out
constraints, identical lam_final=12.0, n_candidates=56, explore_iters=10, mm_iters=12, seed=0.
Reuses the already-completed 9-band 3D run (2026-11-30_1726_intercept_reuse_56x22_priced) and
runs Binary (1k-10k / 10k-25k ft) and Pure 2D (1k-25k ft), then scores all three arms on
the same common 3D & 2D metrics, chart simplicity, in-sample replay, and 11-wave held-out replay.
"""
from __future__ import annotations

import dataclasses
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import numpy as np

repo = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(repo / "scripts"))
from measure_route_shaping import Audit, decode_chain
from mountaincarve.adsb.airports import KDFW
from mountaincarve.adsb.waves import (
    build_waves_from_adsb,
    load_all_demand,
    make_kdfw_18r_env,
    select_benchmark_waves,
)
from mountaincarve.chart.extract import extract_chart
from mountaincarve.chart.sequencer import ChartSequencerConfig, solve_wave_on_chart
from mountaincarve.env import _outside_final_runs, wave_occupancy
from mountaincarve.grid import Grid3D
from mountaincarve.inner.sequencer import SequencerConfig
from mountaincarve.inner.simulator import StrangetideSimulator
from mountaincarve.monitor import RunRecorder
from mountaincarve.outer.phase1 import run_phase1
from mountaincarve.outer.schedule import Phase1Config

out_dir = Path(__file__).resolve().parent
base_env = make_kdfw_18r_env(cell_nm=2.0)
df = load_all_demand(repo / "data" / "adsb" / "KDFW" / "demand")
all_waves = build_waves_from_adsb(df, KDFW, "18R", base_env.frame, max_waves=40, max_flights=6)
bench = select_benchmark_waves(all_waves, n_nominal=3, n_burst=3)
train_raw_ids = {w.wave_id.split("_KDFW_")[1] for w in bench}
unseen = [w for w in all_waves if w.wave_id.split("KDFW_")[1] not in train_raw_ids]
heldout = [w for w in unseen if w.kind != "burst"][:6] + [w for w in unseen if w.kind == "burst"][:6]

p1_cfg = Phase1Config(explore_iters=10, mm_iters=12, lam_final=12.0, min_batch_size=4)
seq_cfg = SequencerConfig(
    beam_width=2, cps=2, n_candidates=56, top_k=5, eta_tol_s=35.0, run_1opt=True, seed=0
)
chart_cfg = ChartSequencerConfig(turn_in_mode="turn_in_node", beam_width=2, cps=2)


def make_env_with_z(z_edges: tuple[float, ...]):
    g = base_env.grid
    new_g = Grid3D(x0=g.x0, y0=g.y0, cell_nm=g.cell_nm, nx=g.nx, ny=g.ny, z_edges=z_edges)
    return dataclasses.replace(base_env, grid=new_g)


def upstream_metrics(tracks_by_wave: dict[str, dict], sim: StrangetideSimulator) -> dict[str, float]:
    """Compute common 3D (9-band) and 2D (1-band) upstream concentration, track spread, fuel, delay."""
    g3 = base_env.grid
    g2 = Grid3D(x0=g3.x0, y0=g3.y0, cell_nm=g3.cell_nm, nx=g3.nx, ny=g3.ny, z_edges=(1_000.0, 25_000.0))
    rho3 = g3.zeros()
    rho2 = g2.zeros()
    exclude = base_env.faf_gate.min_stabilized_nm + 0.5
    fuels, delays = [], []
    by_fix: dict[str, list[np.ndarray]] = {}
    for w in bench:
        tracks = tracks_by_wave[w.wave_id]
        rho3 += wave_occupancy(tracks, g3)
        rho2 += wave_occupancy(tracks, g2)
        noms = sim.get_wave_nominals(w)
        for f in w.flights:
            tr = tracks[f.flight_id]
            fuels.append(tr.fuel_kg)
            delays.append(max(0.0, tr.faf_time_s - noms[f.flight_id].t_nom_s))
            runs = [p[:, :2] for p, _ in _outside_final_runs(tr.xyz, exclude) if len(p) >= 2]
            pts = np.vstack(runs) if runs else tr.xyz[:, :2]
            d = np.diff(pts, axis=0)
            cum = np.r_[0.0, np.cumsum(np.hypot(d[:, 0], d[:, 1]))]
            grid_s = np.linspace(0.0, max(float(cum[-1]), 1e-6), 64)
            sig = np.column_stack([np.interp(grid_s, cum, pts[:, 0]), np.interp(grid_s, cum, pts[:, 1])])
            by_fix.setdefault(f.entry_fix, []).append(sig)
    rho3 /= len(bench)
    rho2 /= len(bench)

    def conc(rho, g):
        xc = g.x0 + (np.arange(g.nx) + 0.5) * g.cell_nm
        yc = g.y0 + (np.arange(g.ny) + 0.5) * g.cell_nm
        mask = ~((xc[None, :] >= -exclude) & (np.abs(yc[:, None]) <= 1.0))
        up = rho[:, mask]
        occ = float(np.sum(up > 0))
        s = up[up > 0]
        p = s / np.sum(s)
        eff = float(np.exp(-np.sum(p * np.log(p))))
        return occ, eff

    def pair_dist(arrs: list[np.ndarray]) -> float:
        ds = [
            float(np.mean(np.hypot(a[:, 0] - b[:, 0], a[:, 1] - b[:, 1])))
            for i, a in enumerate(arrs)
            for b in arrs[i + 1 :]
        ]
        return float(np.mean(ds)) if ds else 0.0

    occ3, eff3 = conc(rho3, g3)
    occ2, eff2 = conc(rho2, g2)
    dnw = pair_dist(by_fix["NW"])
    dsw = pair_dist(by_fix["SW"])
    nnw = len(by_fix["NW"]) * (len(by_fix["NW"]) - 1) / 2
    nsw = len(by_fix["SW"]) * (len(by_fix["SW"]) - 1) / 2
    dpool = (nnw * dnw + nsw * dsw) / (nnw + nsw)
    return {
        "occ_3d": occ3,
        "eff_3d": eff3,
        "occ_2d": occ2,
        "eff_2d": eff2,
        "dist_NW_nm": dnw,
        "dist_SW_nm": dsw,
        "dist_pooled_nm": dpool,
        "fuel_mean_kg": float(np.mean(fuels)),
        "delay_mean_s": float(np.mean(delays)),
        "delay_p90_s": float(np.percentile(delays, 90)),
    }


def eval_arm(label: str, env, tracks_by_wave: dict[str, dict], p1_res, sim: StrangetideSimulator, wall_s: float):
    chart = extract_chart(p1_res, env, sim, replay_prune=True, turn_in_mode="turn_in_node")
    in_sols = [solve_wave_on_chart(w, chart, env, sim, config=chart_cfg) for w in bench]
    ho_sols = [solve_wave_on_chart(w, chart, env, sim, config=chart_cfg) for w in heldout]
    m = upstream_metrics(tracks_by_wave, sim)
    nw_sup = sorted([b.support_count for b in chart.branches if b.entry_fix == "NW"], reverse=True)
    sw_sup = sorted([b.support_count for b in chart.branches if b.entry_fix == "SW"], reverse=True)
    n_cross = sum(1 for v in chart.validation if v.startswith("crossing_altitude:"))
    n_fit = sum(1 for v in chart.validation if "fit below thresholds" in v)
    return {
        "label": label,
        "wall_s": wall_s,
        "p1_ok": len(p1_res.feasible_wave_ids),
        "branches": chart.branch_count,
        "nw_sup": nw_sup,
        "sw_sup": sw_sup,
        "unassigned": len(chart.unassigned),
        "n_cross": n_cross,
        "n_fit": n_fit,
        "in_ok": sum(1 for s in in_sols if s.chart_only_feasible),
        "in_off": sum(s.n_off_chart_interventions for s in in_sols),
        "ho_ok": sum(1 for s in ho_sols if s.chart_only_feasible),
        "ho_nom": sum(1 for w, s in zip(heldout, ho_sols) if w.kind != "burst" and s.chart_only_feasible),
        "ho_burst": sum(1 for w, s in zip(heldout, ho_sols) if w.kind == "burst" and s.chart_only_feasible),
        "ho_off": sum(s.n_off_chart_interventions for s in ho_sols),
        **m,
    }


results = []

# 1. Baseline 9-band 3D (rebuilt from already-completed 1726 run)
audit9 = Audit(repo / "output" / "2026-11-30_1726_intercept_reuse_56x22_priced")
sim9 = audit9.sim
trajs9 = {}
rho9 = base_env.grid.zeros()
for w in bench:
    row = audit9.snapshots[-1]["waves"][w.wave_id]
    chains = {r["flight_id"]: decode_chain(r["chain"]) for r in row["flights"]}
    tracks = {f.flight_id: sim9.simulate_chains_batch(f, [chains[f.flight_id]], w.wind)[0] for f in w.flights}
    trajs9[w.wave_id] = SimpleNamespace(chains=chains, trajectories=tracks)
    rho9 += wave_occupancy(tracks, base_env.grid)
p1_9 = SimpleNamespace(
    waves=bench,
    feasible_wave_ids=[w.wave_id for w in bench],
    solutions=trajs9,
    rho=rho9 / len(bench),
)
results.append(eval_arm("9-band 3D (2k ft)", base_env, {k: v.trajectories for k, v in trajs9.items()}, p1_9, sim9, 391.9))

# 2. Binary Low/High (1k-10k / 10k-25k ft) and Pure 2D (1k-25k ft)
for slug, label, z_edges in (
    ("binary_2band", "Binary 2-band (1-10k / 10-25k)", (1_000.0, 10_000.0, 25_000.0)),
    ("pure_2d", "Pure 2D (1-25k)", (1_000.0, 25_000.0)),
):
    env_arm = make_env_with_z(z_edges)
    sim_arm = StrangetideSimulator(env_arm)
    t0 = time.perf_counter()
    with RunRecorder(out_dir / "monitor" / slug, name=label, sim=sim_arm) as rec:
        p1 = run_phase1(bench, env_arm, sim_arm, config=p1_cfg, seq_config=seq_cfg, observer=rec)
    wall = time.perf_counter() - t0
    tracks_map = {wid: p1.solutions[wid].trajectories for wid in p1.feasible_wave_ids}
    res_arm = eval_arm(label, env_arm, tracks_map, p1, sim_arm, wall)
    results.append(res_arm)
    print(f"Finished {label} in {wall:.1f}s: branches={res_arm['branches']}, in={res_arm['in_ok']}/6, ho={res_arm['ho_ok']}/11, eff2d={res_arm['eff_2d']:.1f}, eff3d={res_arm['eff_3d']:.1f}", flush=True)

lines = [
    "# Experiment 1: Vertical Band Resolution Ablation (9-band 3D vs Binary Low/High vs Pure 2D)",
    "",
    "All three arms use the exact same 6 training waves, 11 held-out unseen waves, `lam_final=12.0`, `n_candidates=56`, `explore_iters=10`, `mm_iters=12`, `seed=0`, and identical 3D hard separation (3 NM / 1,000 ft) and keep-out constraints.",
    "",
    "## Completion, chart simplicity, and off-chart interventions (reported separately)",
    "",
    "| Arm | Phase 1 | Branches | NW support | SW support | Unassigned | Fit / Crossing findings | In-sample (6) | Held-out (11) | Off-chart |",
    "| :--- | :---: | :---: | :--- | :--- | :---: | :---: | :---: | :---: | :---: |",
]
for r in results:
    lines.append(
        f"| {r['label']} | {r['p1_ok']}/6 | **{r['branches']}** | {r['nw_sup']} | {r['sw_sup']} | "
        f"{r['unassigned']} | {r['n_fit']} / {r['n_cross']} | **{r['in_ok']}/6** | "
        f"**{r['ho_ok']}/11** ({r['ho_nom']}/6 nom, {r['ho_burst']}/5 burst) | {r['in_off'] + r['ho_off']} |"
    )

lines += [
    "",
    "## Common-grid upstream concentration and operational metrics (6 training waves / 36 flights)",
    "",
    "| Arm | 2D occ cells | 2D eff cells | 3D occ cells | 3D eff cells | Dist NW (NM) | Dist SW (NM) | Dist pooled (NM) | Fuel (kg) | Delay mean / p90 (s) |",
    "| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | :---: |",
]
for r in results:
    lines.append(
        f"| {r['label']} | {r['occ_2d']:.0f} | {r['eff_2d']:.1f} | {r['occ_3d']:.0f} | {r['eff_3d']:.1f} | "
        f"{r['dist_NW_nm']:.2f} | {r['dist_SW_nm']:.2f} | {r['dist_pooled_nm']:.2f} | "
        f"{r['fuel_mean_kg']:.2f} | {r['delay_mean_s']:.1f} / {r['delay_p90_s']:.1f} |"
    )

(out_dir / "exp01_vertical_ablation.md").write_text("\n".join(lines) + "\n", encoding="utf8")
(out_dir / "README.md").write_text(
    "# Vertical band resolution ablation (2026-11-30)\n\n"
    "- [exp01_vertical_ablation.md](exp01_vertical_ablation.md) — 9-band 3D vs Binary Low/High (1–10k / 10–25k ft) vs Pure 2D (1–25k ft) trail grid\n",
    encoding="utf8",
)
print("\n".join(lines))
