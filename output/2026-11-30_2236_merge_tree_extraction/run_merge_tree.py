"""Re-extract the 1726 priced run with medoid-consensus + merge-tree Y-feeders,
log to monitor for dashboard inspection, and verify in-sample (6) + held-out (11) replay.
"""
from __future__ import annotations

import shutil
import sys
from pathlib import Path
from types import SimpleNamespace

repo = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(repo / "scripts"))
from measure_route_shaping import Audit, decode_chain
from mountaincarve.adsb.airports import KDFW
from mountaincarve.adsb.waves import build_waves_from_adsb, load_all_demand, select_benchmark_waves
from mountaincarve.chart.extract import extract_chart
from mountaincarve.chart.sequencer import ChartSequencerConfig, solve_wave_on_chart
from mountaincarve.env import FeasibilityReport, wave_occupancy, wave_ops_cost
from mountaincarve.inner.sequencer import SequencerConfig, WaveSolution
from mountaincarve.monitor import RunRecorder
from mountaincarve.outer.phase1 import IterationRecord
from mountaincarve.outer.schedule import Phase1Config

out_dir = Path(__file__).resolve().parent
src_run = repo / "output" / "2026-11-30_1726_intercept_reuse_56x22_priced"
audit = Audit(src_run)
env = audit.env
sim = audit.sim

trajs = {}
rho = env.grid.zeros()
for wid, w in audit.waves.items():
    row = audit.snapshots[-1]["waves"][wid]
    chains = {r["flight_id"]: decode_chain(r["chain"]) for r in row["flights"]}
    tracks = {f.flight_id: sim.simulate_chains_batch(f, [chains[f.flight_id]], w.wind)[0] for f in w.flights}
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
waves_list = list(audit.waves.values())
p1_res = SimpleNamespace(
    waves=waves_list,
    feasible_wave_ids=list(trajs),
    solutions=trajs,
    rho=rho_mean,
)

mon_dir = out_dir / "monitor" / "tree_chart"
if mon_dir.exists():
    shutil.rmtree(mon_dir)

with RunRecorder(mon_dir, name="merge_tree_extraction", sim=sim) as rec:
    rec.on_run_start(
        waves_list,
        env,
        Phase1Config(explore_iters=0, mm_iters=1, lam_final=12.0),
        SequencerConfig(),
        [],
    )
    rec.on_iteration_end(
        IterationRecord(
            iteration=0,
            stage="mm",
            n_waves_eval=len(waves_list),
            n_feasible=len(waves_list),
            n_infeasible=0,
            n_accepted_updates=0,
            mean_j_ops=sum(s.j_ops for s in trajs.values()) / len(trajs),
            penalty=0.0,
            total_objective=sum(s.j_ops for s in trajs.values()) / len(trajs),
            rel_rho_change=0.0,
            lam=12.0,
            alpha=0.5,
            eps=0.05,
            sigma_nm=0.0,
            motif_count=0,
        ),
        rho_mean,
        env.grid.zeros(),
        trajs,
    )
    chart = extract_chart(p1_res, env, sim, replay_prune=True)
    rec.log_chart(chart, "extracted")

    df = load_all_demand(repo / "data" / "adsb" / "KDFW" / "demand")
    all_waves = build_waves_from_adsb(df, KDFW, "18R", env.frame, max_waves=40, max_flights=6)
    train_waves = select_benchmark_waves(all_waves, n_nominal=3, n_burst=3)
    train_raw_ids = {w.wave_id.split("_KDFW_")[1] for w in train_waves}
    unseen = [w for w in all_waves if w.wave_id.split("KDFW_")[1] not in train_raw_ids]
    heldout = [w for w in unseen if w.kind != "burst"][:6] + [w for w in unseen if w.kind == "burst"][:6]

    cfg = ChartSequencerConfig(turn_in_mode="turn_in_node", beam_width=2, cps=2)
    in_sols = [(w, solve_wave_on_chart(w, chart, env, sim, config=cfg)) for w in audit.waves.values()]
    ho_sols = [(w, solve_wave_on_chart(w, chart, env, sim, config=cfg)) for w in heldout]
    rec.log_table(
        "In-sample replay",
        [
            {
                "wave": w.wave_id,
                "complete": s.chart_only_feasible,
                "off_chart": s.n_off_chart_interventions,
                "reason": "; ".join(s.feasibility.reasons[:2]),
            }
            for w, s in in_sols
        ],
    )

in_ok = sum(1 for _, s in in_sols if s.chart_only_feasible)
ho_ok = sum(1 for _, s in ho_sols if s.chart_only_feasible)
ho_nom = sum(1 for w, s in ho_sols if w.kind != "burst" and s.chart_only_feasible)
ho_burst = sum(1 for w, s in ho_sols if w.kind == "burst" and s.chart_only_feasible)

lines = [
    "# Experiment 1: Merge-Tree Chart Extraction on 1726 Priced Bank",
    "",
    f"- Extracted branches: **{chart.branch_count}** (unassigned source flights: **{len(chart.unassigned)}**)",
    f"- In-sample chart-only completion: **{in_ok}/{len(in_sols)}**, off-chart interventions: **{sum(s.n_off_chart_interventions for _, s in in_sols)}**",
    f"- Held-out unseen completion: **{ho_ok}/{len(ho_sols)}** (**{ho_nom}/6 nominal, {ho_burst}/5 burst**), off-chart interventions: **{sum(s.n_off_chart_interventions for _, s in ho_sols)}**",
    "",
    "## Extracted tree branches",
    "",
]
for b in chart.branches:
    nodes_str = " -> ".join(f"{n.ident}({n.x_nm:.1f},{n.y_nm:.1f})" for n in b.nodes)
    lines.append(
        f"- `{b.branch_id}` (sup={b.support_count}, edge={b.transition_support:.2f}, turn={b.turn_support:.2f}): {nodes_str}"
    )

lines += [
    "",
    "## Validation findings",
    "",
    *([f"- {v}" for v in chart.validation] or ["- None"]),
    "",
    "## In-sample replay (6 waves)",
    "",
    "| Wave | Complete | Off-chart | Failure |",
    "| :--- | :---: | :---: | :--- |",
]
for w, s in in_sols:
    lines.append(f"| {w.wave_id} | {s.chart_only_feasible} | {s.n_off_chart_interventions} | {'; '.join(s.feasibility.reasons[:2])} |")

(out_dir / "exp01_merge_tree_replay.md").write_text("\n".join(lines) + "\n", encoding="utf8")
(out_dir / "README.md").write_text(
    "# Merge-tree chart extraction verification (2026-11-30)\n\n"
    "- [exp01_merge_tree_replay.md](exp01_merge_tree_replay.md) — Medoid-consensus centerline + Y-feeder + trunk snapping on `2026-11-30_1726_intercept_reuse_56x22_priced`\n",
    encoding="utf8",
)
print("\n".join(lines))
