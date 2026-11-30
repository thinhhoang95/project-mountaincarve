"""Reproduce the two-angle base check and per-wave 3D prescreen overlap."""
from collections import Counter, defaultdict
from pathlib import Path
import numpy as np
from mountaincarve.adsb.airports import KDFW
from mountaincarve.adsb.waves import build_waves_from_adsb, load_all_demand, make_kdfw_18r_env
from mountaincarve.env import check_trajectory_against_scheduled
from mountaincarve.inner.grammar import EditChain, StabilizedJoin
from mountaincarve.inner.prescreen import _analytic_xyz, nominal_profile
from mountaincarve.inner.simulator import StrangetideSimulator, build_edit_geometry

env = make_kdfw_18r_env(cell_nm=2)
waves = build_waves_from_adsb(load_all_demand(Path("data/adsb/KDFW/demand")), KDFW, "18R",
                              env.frame, max_waves=40, max_flights=6)
sim = StrangetideSimulator(env)
counts = defaultdict(Counter)
overlap = defaultdict(list)
failures = set()
for wave in waves:
    for flight in wave.flights:
        chains = [EditChain(join=StabilizedJoin(4, angle)) for angle in (20, 30)]
        for chain, tr in zip(chains, sim.simulate_chains_batch(flight, chains, wave.wind)):
            ok, reasons = check_trajectory_against_scheduled(tr, flight.wake, [], env)
            counts[chain.join.intercept_deg, flight.entry_fix][ok] += 1
            if not ok:
                failures.add((wave.wave_id, flight.flight_id, tuple(reasons)))
            if ok and chain.join.intercept_deg == 30 and any(w in wave.wave_id for w in ("w008", "w014")):
                info = sim.get_wave_nominals(wave)[flight.flight_id]
                geom = build_edit_geometry(flight, chain, env.faf_gate)
                xyz = _analytic_xyz(geom, flight.entry_alt_ft, 3100, nominal_profile(info))
                a, b = env.grid.occupancy(xyz) > 0, env.grid.occupancy(tr.xyz) > 0
                overlap[wave.wave_id].append(np.sum(a & b) / np.sum(a | b))
lines = ["# Base-route verification", "", f"{len(waves)} waves. Both angles use the same seed-free geometry.", "",
         "| Limit | Stream | Flyable | Total |", "|---:|---|---:|---:|"]
for (angle, stream), c in sorted(counts.items()):
    lines.append(f"| {angle} | {stream} | {c[True]} | {c.total()} |")
lines += ["", "## Individual flight failures", ""]
for wave, fid, reasons in sorted(failures):
    lines.append(f"- {wave}, {fid}. " + ", ".join(reasons))
lines += ["", "## Nominal 3D occupied-cell Jaccard", ""]
for wave, values in sorted(overlap.items()):
    lines.append(f"- {wave} mean {np.mean(values):.3f}, range {min(values):.3f}–{max(values):.3f}.")
Path(__file__).with_name("exp02_base_verification.md").write_text("\n".join(lines) + "\n", encoding="utf8")
print("\n".join(lines))
