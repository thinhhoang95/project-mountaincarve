"""Cross-score saved feasible whole-wave plans. No new search or chart fitting."""
from itertools import product
from pathlib import Path
import sys

import numpy as np

here = Path(__file__).resolve().parent
root = here.parents[1]
sys.path.insert(0, str(root / "scripts"))
from measure_route_shaping import Audit, decode_chain
from mountaincarve.env import check_wave_feasibility, wave_occupancy, wave_ops_cost
from mountaincarve.penalty import PenaltyParams, mm_weights, penalty_value

batch = root / "output/2026-11-29_2348_lambda_ablation"
audits = [Audit(batch / arm) for arm in ("zero", "priced")]
zero, priced = audits
assert zero.cohort == priced.cohort
assert zero.manifest["waves"] == priced.manifest["waves"]
assert zero.manifest["sequencer_config"] == priced.manifest["sequencer_config"]
assert zero.manifest["env"] == priced.manifest["env"]
assert priced.manifest["phase1_config"]["mm_sigma_nm"] == 0
params = PenaltyParams(**priced.manifest["phase1_result"]["final_params"])
ids = sorted(priced.cohort)
banks = []
for audit in audits:
    rows = []
    for wid in ids:
        wave = audit.waves[wid]
        saved = audit.snapshots[-1]["waves"][wid]
        nom = audit.sim.get_wave_nominals(wave)
        tracks = {}
        for row in saved["flights"]:
            fid = row["flight_id"]
            tr, = audit.sim.simulate_chains_batch(wave.flight_by_id(fid), [decode_chain(row["chain"])], wave.wind)
            assert abs(tr.faf_time_s - row["faf_time_s"]) < 1e-5
            assert abs(nom[fid].t_nom_s - row["t_ref_s"]) < 1e-5
            tracks[fid] = tr
        assert check_wave_feasibility(wave, tracks, audit.env).feasible
        ops = wave_ops_cost(tracks, {fid: v.t_nom_s for fid, v in nom.items()}, audit.env)
        assert abs(ops - saved["j_ops"]) < 1e-5
        rows.append((ops, wave_occupancy(tracks, audit.env.grid)))
    banks.append(rows)

def score(bits):
    rows = [banks[b][i] for i,b in enumerate(bits)]
    return np.mean([j for j,_ in rows]) + penalty_value(np.mean([r for _,r in rows], axis=0), params)

full = (1,) * len(ids)
scores = {b: score(b) for b in product((0,1), repeat=len(ids))}
best = min(scores, key=scores.get)
assert abs(scores[full] - priced.manifest["phase1_result"]["mm_objectives"][-1]) < 1e-5
w = mm_weights(np.mean([r for _,r in banks[1]],axis=0), params)
lines = ["# Cross-scoring feasible wave plans", "",
         "Both arms completed all six Phase 1 waves with zero off-chart interventions. This audit replays their saved edit chains and verifies the hard wave checks, reference times, FAF times and operational costs. Chart-only replay was evaluated in the parent ablation. The mixed portfolios have no extracted chart.", "",
         "All scores use the priced run’s fixed objective, including its actual occupancy normalization. Lower is better.", "",
         f"- Zero-price plans: {scores[(0,)*len(ids)]:.5f}",
         f"- Priced plans: {scores[full]:.5f}",
         f"- Lowest of {len(scores)} feasible whole-wave combinations: {scores[best]:.5f}",
         "- Priced-arm waves in the lowest-scoring combination: " + ", ".join(wid for wid,b in zip(ids,best) if b), "",
         "## Single-wave replacements at the final priced incumbent", "",
         "Each row replaces the priced solution with its zero-price counterpart. A negative surrogate change meets the MM improvement test. The surrogate column is a per-wave difference; the true objective column includes the bank mean.", "",
         "| Wave | Surrogate change | True objective change |", "|---|---:|---:|"]
for i,wid in enumerate(ids):
    j0,r0 = banks[0][i]
    j1,r1 = banks[1][i]
    bits = tuple(int(i != k) for k in range(len(ids)))
    lines.append(f"| {wid} | {j0-j1+np.vdot(w,r0-r1):.4f} | {scores[bits]-scores[full]:.4f} |")
(here/"exp01_cross_score.md").write_text("\n".join(lines)+"\n",encoding="utf8")
(here/"README.md").write_text("# Fixed-objective audit\n\n- [Common-objective scores and single-wave substitutions](exp01_cross_score.md)\n- Source runs: [matched ablation](../2026-11-29_2348_lambda_ablation/README.md)\n- Reproduce from the repository root in the configured uv environment by running the batch’s audit.py script.\n",encoding="utf8")
print("\n".join(lines))
