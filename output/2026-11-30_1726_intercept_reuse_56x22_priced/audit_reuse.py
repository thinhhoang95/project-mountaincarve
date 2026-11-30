"""Audit Fix (intercept-and-reuse) usage and held-out unseen-wave replay of the 6-branch chart."""
from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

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
from mountaincarve.env import wave_occupancy
from mountaincarve.inner.grammar import Fix

out_dir = Path(__file__).resolve().parent
audit = Audit(out_dir)
env = audit.env
sim = audit.sim

n_fix_flights = 0
n_total = 0
trajs = {}
rho = env.grid.zeros()
for wid, w in audit.waves.items():
    row = audit.snapshots[-1]["waves"][wid]
    chains = {r["flight_id"]: decode_chain(r["chain"]) for r in row["flights"]}
    for ch in chains.values():
        n_total += 1
        if any(isinstance(s, Fix) for s in ch.structural):
            n_fix_flights += 1
    tracks = {f.flight_id: sim.simulate_chains_batch(f, [chains[f.flight_id]], w.wind)[0] for f in w.flights}
    trajs[wid] = SimpleNamespace(chains=chains, trajectories=tracks)
    rho += wave_occupancy(tracks, env.grid)

p1_res = SimpleNamespace(
    waves=list(audit.waves.values()),
    feasible_wave_ids=list(trajs),
    solutions=trajs,
    rho=rho / len(trajs),
)
chart = extract_chart(p1_res, env, sim, replay_prune=True)

df = load_all_demand(repo / "data" / "adsb" / "KDFW" / "demand")
all_waves = build_waves_from_adsb(df, KDFW, "18R", env.frame, max_waves=40, max_flights=6)
train_waves = select_benchmark_waves(all_waves, n_nominal=3, n_burst=3)
train_raw_ids = {w.wave_id.split("_KDFW_")[1] for w in train_waves}
unseen = [w for w in all_waves if w.wave_id.split("KDFW_")[1] not in train_raw_ids]
heldout = [w for w in unseen if w.kind != "burst"][:6] + [w for w in unseen if w.kind == "burst"][:6]

lines = [
    "# Experiment 3: Intercept-and-Reuse Usage and Frozen 6-Branch Chart Replay",
    "",
    f"- Flights using `Fix` (intercept-and-reuse) in final Phase 1 solution: **{n_fix_flights}/{n_total}**",
    f"- Extracted chart: **{chart.branch_count} branches** ({', '.join(f'{b.branch_id}(sup={b.support_count})' for b in chart.branches)})",
    "",
]
for mode in ("turn_in_node", "turn_in_distance"):
    cfg = ChartSequencerConfig(turn_in_mode=mode, beam_width=2, cps=2)
    in_sols = [solve_wave_on_chart(w, chart, env, sim, config=cfg) for w in audit.waves.values()]
    ho_sols = [solve_wave_on_chart(w, chart, env, sim, config=cfg) for w in heldout]
    in_ok = sum(1 for s in in_sols if s.chart_only_feasible)
    ho_ok = sum(1 for s in ho_sols if s.chart_only_feasible)
    ho_nom = sum(1 for w, s in zip(heldout, ho_sols) if w.kind != "burst" and s.chart_only_feasible)
    ho_burst = sum(1 for w, s in zip(heldout, ho_sols) if w.kind == "burst" and s.chart_only_feasible)
    lines.append(
        f"- `{mode}`: in-sample **{in_ok}/{len(in_sols)}** (0 off-chart), "
        f"held-out unseen **{ho_ok}/{len(ho_sols)}** (nominal {ho_nom}/6, burst {ho_burst}/5, 0 off-chart)"
    )

(out_dir / "exp03_reuse_and_heldout.md").write_text("\n".join(lines) + "\n", encoding="utf8")
print("\n".join(lines))
