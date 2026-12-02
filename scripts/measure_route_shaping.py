"""Audit a monitored run, or compare two strictly matched runs on common feasible waves.

The monitor downsamples the displayed track. Re-simulate its recorded chains and check
fuel and FAF time before computing upstream occupancy and lateral distance.
"""
from __future__ import annotations

import argparse
import json
import math
from collections import defaultdict
from itertools import combinations
from pathlib import Path

import numpy as np

from mountaincarve.adsb.waves import load_all_demand, make_kdfw_18r_env
from mountaincarve.env import ArrivalFlight, ArrivalWave, WindSpec, _outside_final_runs, wave_occupancy
from mountaincarve.inner.grammar import Arc, Dogleg, EditChain, Fix, Speed, StabilizedJoin, Vector
from mountaincarve.inner.simulator import StrangetideSimulator


def decode_chain(row):
    types = {"Arc": Arc, "Speed": Speed, "Vector": Vector, "Dogleg": Dogleg, "Fix": Fix}
    parts = [types[t["kind"]](**{k: v for k, v in t.items() if k != "kind"})
             for t in row["tokens"]]
    return EditChain(tuple(t for t in parts if not isinstance(t, (Dogleg, Fix))),
                     StabilizedJoin(**row["join"]),
                     tuple(t for t in parts if isinstance(t, (Dogleg, Fix))))


def signature(tr, exclude):
    runs = [p[:, :2] for p, _ in _outside_final_runs(tr.xyz, exclude) if len(p) >= 2]
    if not runs:
        return None
    starts = np.concatenate([p[:-1] for p in runs])
    ends = np.concatenate([p[1:] for p in runs])
    lengths = np.linalg.norm(ends-starts, axis=1)
    keep = lengths > 1e-9
    starts, ends, lengths = starts[keep], ends[keep], lengths[keep]
    if not len(lengths):
        return None
    cum = np.r_[0, np.cumsum(lengths)]
    stations = np.linspace(0, cum[-1], 64)
    ix = np.searchsorted(cum[1:], stations).clip(max=len(lengths)-1)
    return starts[ix] + ((stations-cum[ix])/lengths[ix])[:, None]*(ends[ix]-starts[ix])


class Audit:
    def __init__(self, path):
        self.path = path
        run = path / "monitor" / "phase1"
        self.manifest = json.loads((run/"manifest.json").read_text())
        self.snapshots = [json.loads(p.read_text()) for p in sorted((run/"snapshots").glob("iter_*.json"))]
        self.chart = json.loads((run/"snapshots"/"chart_extracted.json").read_text())["chart"]
        self.waves = {w["wave_id"]: ArrivalWave(w["wave_id"], tuple(ArrivalFlight(**f) for f in w["flights"]),
                       WindSpec(**w["wind"]), w["kind"], w["source_meta"]) for w in self.manifest["waves"]}
        grid_meta = self.manifest["env"]["grid"]
        self.env = make_kdfw_18r_env(
            cell_nm=grid_meta["cell_nm"],
            z_edges=tuple(grid_meta["z_edges"]),
        )
        self.sim = StrangetideSimulator(self.env)
        self.cohort = set(self.manifest["phase1_result"]["feasible_wave_ids"])

    def measure(self, snap, cohort, adsb):
        exclude = self.env.faf_gate.min_stabilized_nm + 0.5
        rho = self.env.grid.zeros()
        fuels, delays, obs, refs, times = [], [], [], [], []
        sigs = defaultdict(list)
        for wid in sorted(cohort):
            w = self.waves[wid]
            row = snap["waves"][wid]
            if not row["feasible"]:
                raise ValueError(f"Incomplete wave {wid} in scored cohort")
            trajs = {}
            for record in row["flights"]:
                f = w.flight_by_id(record["flight_id"])
                chain = decode_chain(record["chain"])
                tr, = self.sim.simulate_chains_batch(f, [chain], w.wind)
                if not (tr.strangetide_feasible and abs(tr.faf_time_s-record["faf_time_s"]) < 1e-5
                        and abs(tr.fuel_kg-record["fuel_kg"]) < 1e-5):
                    raise ValueError(f"Rollout differs from recorded flight {wid}/{f.flight_id}")
                trajs[f.flight_id] = tr
                fuels.append(tr.fuel_kg)
                delays.append(record["delay_s"])
                if f.flight_id in adsb and math.isfinite(adsb[f.flight_id]):
                    obs.append(adsb[f.flight_id])
                    refs.append(record["t_nom_s"]-f.entry_time_s)
                    times.append(tr.faf_time_s-f.entry_time_s)
                sig = signature(tr, exclude)
                if sig is not None:
                    sigs[f.entry_fix].append(sig)
            rho += wave_occupancy(trajs, self.env.grid, exclude_final_nm=exclude)
        positive = np.sort(rho[rho > 1e-6])
        mass = positive / positive.sum()
        pair = {stream: [np.linalg.norm(a-b, axis=1).mean() for a,b in combinations(arrays,2)]
                for stream, arrays in sigs.items()}
        return {
            "waves": len(cohort), "flights": len(fuels), "fuel_total_kg": sum(fuels),
            "fuel_mean_kg": np.mean(fuels), "delay_mean_s": np.mean(delays),
            "delay_p90_s": np.percentile(delays,90), "delay_max_s": max(delays),
            "occupied_cells": len(positive), "effective_cells": 1/(mass@mass),
            "top_20pct_share": mass[-math.ceil(0.2*len(mass)):].sum(),
            **{f"distance_{k}_nm": np.mean(v) for k,v in pair.items() if v},
            "distance_pooled_nm": np.mean([d for v in pair.values() for d in v]),
            "adsb_matches": len(obs), "adsb_transit_mean_s": np.mean(obs) if obs else None,
            "ref_transit_mean_s": np.mean(refs) if refs else None,
            "flown_transit_mean_s": np.mean(times) if times else None,
        }

    def movement(self):
        tracks = {}
        changed = set()
        for snap in self.snapshots:
            if not snap["stage"].startswith("explore"):
                continue
            for wid,row in snap["waves"].items():
                if wid not in self.cohort or not row["feasible"]:
                    continue
                for f in row["flights"]:
                    key = wid, f["flight_id"]
                    xy = np.column_stack([f["traj"]["x"], f["traj"]["y"]])
                    d = np.r_[0, np.cumsum(np.linalg.norm(np.diff(xy, axis=0), axis=1))]
                    s = np.linspace(0, d[-1], 64)
                    sig = np.column_stack([np.interp(s, d, xy[:,i]) for i in (0,1)])
                    if key in tracks and np.linalg.norm(sig-tracks[key], axis=1).mean() >= 0.25:
                        changed.add(key)
                    tracks.setdefault(key, sig)
        return len(changed), len(tracks)

    def status(self):
        phase = self.manifest["phase1_result"]
        replay = next((t["rows"] for t in self.manifest.get("tables",[]) if t["title"]=="Chart-only replay"), None)
        lines = [f"- Phase 1 completed {len(self.cohort)}/{len(self.waves)} waves. Excluded waves: "
                 + (", ".join(phase["excluded_wave_ids"]) or "none") + ".",
                 "- Phase 1 off-chart interventions " + str(sum(row["counts"]["off_chart"]
                    for row in self.snapshots[-1]["waves"].values())) + "."]
        if replay is not None:
            failed = [r["wave"] for r in replay if not r["complete"]]
            lines.append(f"- Chart-only replay completed {len(replay)-len(failed)}/{len(replay)}. "
                         f"Off-chart interventions {sum(r['off_chart'] for r in replay)}. Incomplete waves: "
                         + (", ".join(failed) or "none") + ".")
        mm = [s["record"] for s in self.snapshots if s["stage"]=="mm"]
        exp = [s["record"]["rel_rho_change"] for s in self.snapshots if s["stage"]=="explore_B"]
        trace = phase["mm_objectives"]
        lines += ["", "## Route movement and MM", ""]
        changed,total = self.movement()
        lines += [f"- {changed}/{total} flights moved at least 0.25 NM on average from their first "
                  "accepted exploration route (64 corresponding horizontal stations).",
                  f"- Mean explore_B relative occupancy change {np.mean(exp):.4f}.",
                  f"- MM accepted {[r['n_accepted_updates'] for r in mm]} wave updates. "
                  f"Objective {trace[0]:.4f} to {trace[-1]:.4f}. Monotone {phase['mm_objective_monotone']}.",
                  "", "## Chart support", ""]
        for fix in sorted({f.entry_fix for w in self.waves.values() for f in w.flights}):
            support = sorted([b["support_count"] for b in self.chart["branches"] if b["entry_fix"]==fix], reverse=True)
            total = sum(f.entry_fix==fix for wid in self.cohort for f in self.waves[wid].flights)
            lines.append(f"- {fix} support {support}, out of {total} stream flights. Top share "
                         f"{(max(support,default=0)/max(1,total)):.1%}.")
        return lines


def report(left, right=None):
    adsb = load_all_demand(Path(__file__).resolve().parents[1]/"data/adsb/KDFW/demand")
    transit = adsb.drop_duplicates("flight_id").set_index("flight_id").transit_s.to_dict()
    if right:
        for field in ("waves", "sequencer_config", "env"):
            if left.manifest[field] != right.manifest[field]:
                raise ValueError(f"Unmatched {field}")
        c1, c2 = (dict(a.manifest["phase1_config"]) for a in (left,right))
        if c1.pop("lam_final") != 0 or c2.pop("lam_final") <= 0 or c1 != c2:
            raise ValueError("Only the final lambda may differ")
        cohort = left.cohort & right.cohort
        first, last = left.measure(left.snapshots[-1],cohort,transit), right.measure(right.snapshots[-1],cohort,transit)
        labels = ("Zero price", "Trail price")
    else:
        cohort = {k for k,v in left.snapshots[0]["waves"].items() if v["feasible"]} & left.cohort
        first, last = (left.measure(s,cohort,transit) for s in (left.snapshots[0],left.snapshots[-1]))
        labels = ("Iteration 0", "Final MM")
    lines = ["# Matched route-shaping measurements", "", "## Completion and interventions", ""]
    for label,a in ([("Run",left)] if not right else list(zip(labels,(left,right)))):
        lines += ["### "+label, ""] + a.status() + [""]
    lines += ["## Paired operational and upstream metrics", "", "Waves scored together: " + ", ".join(sorted(cohort)) + ".", "",
              "Upstream excludes the mandatory final box through 4.5 NM. Top-fifth share uses occupied cells. "
              "Lateral distance averages all same-stream flight pairs at 64 normalized upstream arc-length stations. "
              "ADS-B transit spans the observed boundary to the runway. Simulation spans projected entry to the FAF.",
              "", f"| Metric | {labels[0]} | {labels[1]} |", "|---|---:|---:|"]
    for k,v in first.items():
        lines.append(f"| {k} | {v:.4f} | {last[k]:.4f} |" if v is not None else f"| {k} | n/a | n/a |")
    return "\n".join(lines)+"\n"


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("run", type=Path)
    ap.add_argument("--compare", type=Path)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    args.out.write_text(report(Audit(args.run), Audit(args.compare) if args.compare else None), encoding="utf8")
