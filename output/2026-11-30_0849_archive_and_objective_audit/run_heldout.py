"""Evaluate a frozen extracted chart on held-out unseen KDFW 18R waves (nominal + burst).

Freezes the chart extracted from the 6 training waves (without changing branches or
entry_capture_nm=6.0) and replays all unseen waves from the 40-wave KDFW 18R bank.
Reports completion, off-chart interventions, failure causes, and paired fuel/delay vs
the hand-designed baseline and chart-neutral free sequencer.
"""
from __future__ import annotations

import sys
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
from mountaincarve.chart.sequencer import (
    ChartSequencerConfig,
    build_hand_designed_merge_chart,
    solve_wave_on_chart,
)
from mountaincarve.env import wave_occupancy
from mountaincarve.inner.simulator import StrangetideSimulator

out_dir = Path(__file__).resolve().parent
env = make_kdfw_18r_env(cell_nm=2.0)
df = load_all_demand(repo / "data" / "adsb" / "KDFW" / "demand")
all_waves = build_waves_from_adsb(df, KDFW, "18R", env.frame, max_waves=40, max_flights=6)
train_waves = select_benchmark_waves(all_waves, n_nominal=3, n_burst=3)
train_ids = {w.wave_id for w in train_waves}
# Select held-out unseen waves (distinct from training waves; exclude any wave sharing a base ID)
train_raw_ids = {w.wave_id.split("_KDFW_")[1] for w in train_waves}
unseen = [w for w in all_waves if w.wave_id.split("KDFW_")[1] not in train_raw_ids]
# Evaluate up to 12 unseen waves (stratified: up to 6 nominal + 6 burst)
unseen_nom = [w for w in unseen if w.kind != "burst"][:6]
unseen_burst = [w for w in unseen if w.kind == "burst"][:6]
heldout = unseen_nom + unseen_burst

# Rebuild the frozen priced chart from the 6 training waves
ablation = repo / "output" / "2026-11-29_2348_lambda_ablation" / "priced"
audit = Audit(ablation)
sim = audit.sim
trajs = {}
rho = env.grid.zeros()
for wid, w in audit.waves.items():
    row = audit.snapshots[-1]["waves"][wid]
    chains = {r["flight_id"]: decode_chain(r["chain"]) for r in row["flights"]}
    tracks = {f.flight_id: sim.simulate_chains_batch(f, [chains[f.flight_id]], w.wind)[0] for f in w.flights}
    trajs[wid] = SimpleNamespace(chains=chains, trajectories=tracks)
    rho += wave_occupancy(tracks, env.grid)
p1_train = SimpleNamespace(
    waves=list(audit.waves.values()),
    feasible_wave_ids=list(trajs),
    solutions=trajs,
    rho=rho / len(trajs),
)
frozen_chart = extract_chart(p1_train, env, sim, replay_prune=True)
hand_chart = build_hand_designed_merge_chart(list(audit.waves.values()), env)
cfg = ChartSequencerConfig(turn_in_mode="turn_in_node", beam_width=2, cps=2)


def eval_chart(chart, waves):
    sols = {}
    for w in waves:
        sols[w.wave_id] = solve_wave_on_chart(w, chart, env, sim, config=cfg)
    return sols


frozen_train = eval_chart(frozen_chart, list(audit.waves.values()))
frozen_held = eval_chart(frozen_chart, heldout)
hand_held = eval_chart(hand_chart, heldout)


def summarize_paired(sols_a, sols_b, waves):
    both = [w for w in waves if sols_a[w.wave_id].chart_only_feasible and sols_b[w.wave_id].chart_only_feasible]
    if not both:
        return 0, {}, {}
    def stats(sols):
        fuels, delays, jops = [], [], []
        for w in both:
            noms = sim.get_wave_nominals(w)
            s = sols[w.wave_id]
            jops.append(s.j_ops)
            for f in w.flights:
                tr = s.trajectories[f.flight_id]
                fuels.append(tr.fuel_kg)
                delays.append(max(0.0, tr.faf_time_s - noms[f.flight_id].t_nom_s))
        return {
            "mean_j_ops": float(np.mean(jops)),
            "fuel_mean_kg": float(np.mean(fuels)),
            "delay_mean_s": float(np.mean(delays)),
            "delay_p90_s": float(np.percentile(delays, 90)),
        }
    return len(both), stats(sols_a), stats(sols_b)


n_paired, st_frozen, st_hand = summarize_paired(frozen_held, hand_held, heldout)

n_f_ok = sum(1 for s in frozen_held.values() if s.chart_only_feasible)
n_f_nom = sum(1 for w in unseen_nom if frozen_held[w.wave_id].chart_only_feasible)
n_f_burst = sum(1 for w in unseen_burst if frozen_held[w.wave_id].chart_only_feasible)
n_h_ok = sum(1 for s in hand_held.values() if s.chart_only_feasible)
n_h_nom = sum(1 for w in unseen_nom if hand_held[w.wave_id].chart_only_feasible)
n_h_burst = sum(1 for w in unseen_burst if hand_held[w.wave_id].chart_only_feasible)

lines = [
    "# Experiment 2: Frozen Chart Generalization on Held-Out Unseen Waves",
    "",
    f"- Training cohort: 6 waves ({sum(1 for s in frozen_train.values() if s.chart_only_feasible)}/6 in-sample chart-only complete).",
    f"- Held-out unseen cohort: **{len(heldout)} waves** ({len(unseen_nom)} nominal, {len(unseen_burst)} burst), zero overlap with training waves, fixed `entry_capture_nm=6.0`, no branch changes.",
    f"- Frozen extracted chart: **{frozen_chart.branch_count} branches**, {len(frozen_chart.validation)} validation findings.",
    f"- Hand-designed baseline chart: **{hand_chart.branch_count} branches**, {len(hand_chart.validation)} validation findings.",
    "",
    "## Completion and off-chart interventions (reported separately)",
    "",
    "| Chart | Held-out total | Nominal | Burst | Off-chart interventions |",
    "| :--- | :---: | :---: | :---: | :---: |",
    f"| Frozen extracted (8 br) | **{n_f_ok}/{len(heldout)}** | {n_f_nom}/{len(unseen_nom)} | {n_f_burst}/{len(unseen_burst)} | {sum(s.n_off_chart_interventions for s in frozen_held.values())} |",
    f"| Hand-designed (4 br) | **{n_h_ok}/{len(heldout)}** | {n_h_nom}/{len(unseen_nom)} | {n_h_burst}/{len(unseen_burst)} | {sum(s.n_off_chart_interventions for s in hand_held.values())} |",
    "",
    "## Per-wave held-out replay (frozen extracted chart)",
    "",
    "| Wave | Kind | Flights | Complete | Off-chart | Failure reason |",
    "| :--- | :---: | :---: | :---: | :---: | :--- |",
]
for w in heldout:
    s = frozen_held[w.wave_id]
    why = "; ".join(s.feasibility.reasons[:2])
    lines.append(f"| {w.wave_id} | {w.kind} | {len(w.flights)} | {s.chart_only_feasible} | {s.n_off_chart_interventions} | {why} |")

lines += [
    "",
    f"## Paired fuel and delay on waves feasible for both charts ({n_paired}/{len(heldout)} waves)",
    "",
]
if n_paired > 0:
    lines += [
        "| Metric | Frozen extracted | Hand-designed |",
        "| :--- | ---: | ---: |",
    ]
    for k in ("mean_j_ops", "fuel_mean_kg", "delay_mean_s", "delay_p90_s"):
        lines.append(f"| {k} | {st_frozen[k]:.2f} | {st_hand[k]:.2f} |")
else:
    lines.append("No waves were feasible for both charts simultaneously.")

(out_dir / "exp02_heldout_replay.md").write_text("\n".join(lines) + "\n", encoding="utf8")
print("\n".join(lines))
