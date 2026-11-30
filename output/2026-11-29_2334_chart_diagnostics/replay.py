"""Re-extract and replay the frozen six-wave Phase 1 bank; see README for invocation."""
import argparse
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
from measure_route_shaping import Audit, decode_chain
from mountaincarve.chart.extract import extract_chart
from mountaincarve.chart.sequencer import ChartSequencerConfig, solve_wave_on_chart
from mountaincarve.env import wave_occupancy
from mountaincarve.monitor import RunRecorder

parser = argparse.ArgumentParser()
parser.add_argument("--case", required=True)
args = parser.parse_args()
folder = Path(__file__).resolve().parent
audit = Audit(folder.parent / "2026-11-29_1853_obj3_delayed_price_paths")
trajs = {}
rho = audit.env.grid.zeros()
for wid, w in audit.waves.items():
    row = audit.snapshots[-1]["waves"][wid]
    if not row["feasible"]:
        continue
    chains = {r["flight_id"]:decode_chain(r["chain"]) for r in row["flights"]}
    tracks = {f.flight_id:audit.sim.simulate_chains_batch(f,[chains[f.flight_id]],w.wind)[0] for f in w.flights}
    for r in row["flights"]:
        assert abs(tracks[r["flight_id"]].faf_time_s - r["faf_time_s"]) < 1e-5
    trajs[wid] = SimpleNamespace(chains=chains, trajectories=tracks)
    rho += wave_occupancy(tracks, audit.env.grid)
res = SimpleNamespace(waves=list(audit.waves.values()), feasible_wave_ids=list(trajs), solutions=trajs, rho=rho/len(trajs))
with RunRecorder(folder/"monitor"/args.case, name=args.case, sim=audit.sim) as rec:
    chart = extract_chart(res, audit.env, audit.sim, replay_prune=True)
    rec.log_chart(chart, "extracted")
    lines = ["# Chart replay on the fixed Phase 1 cohort", "", "## Source support and fit", ""]
    for b in chart.branches:
        lines.append(f"- {b.branch_id}, support {b.support_count}, edge {b.transition_support:.3f}, "
                     f"turn {b.turn_support:.3f}. Nodes " + " ".join(n.ident for n in b.nodes))
    lines.extend(["", "## Geometry and transition findings", ""] + list(chart.validation))
    lines.extend(["","## Chart-only completion and interventions",""])
    rows = []
    for w in res.waves:
        r = solve_wave_on_chart(w,chart,audit.env,audit.sim,config=ChartSequencerConfig(beam_width=2))
        rows.append({"wave":w.wave_id,"complete":r.chart_only_feasible,"off_chart":r.n_off_chart_interventions,
                     "reason":"; ".join(r.feasibility.reasons)})
        lines.append(f"- {w.wave_id}, complete {r.chart_only_feasible}, off-chart {r.n_off_chart_interventions}. {rows[-1]['reason']}")
    rec.log_table("Chart-only replay", rows)
    (folder/(args.case+".md")).write_text("\n".join(lines)+"\n",encoding="utf8")
print("\n".join(lines))
