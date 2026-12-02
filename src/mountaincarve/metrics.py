"""Evaluation metrics and paired comparison reporting (plan §3.2, §6 M1).

Enforces the scoring hierarchy:
1. Complete (chart-only) waves first — incomplete waves and off-chart
   interventions are ALWAYS reported separately from fuel and delay.
2. Paired fuel and delay computed strictly over mutually feasible waves, plus
   upper-tail delay (p90 / p95 / max) and branch count.
3. Upstream corridor reuse (excluding the mandatory stabilized final segment).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

import numpy as np

from mountaincarve.env import ArrivalWave, TmaEnvironment, Trajectory4D, wave_occupancy
from mountaincarve.inner.simulator import StrangetideSimulator


@dataclass(frozen=True)
class PolicyWaveEval:
    """Normalized per-wave evaluation record for any policy (Free, Phase 1, Phase 2, Hand)."""

    wave_id: str
    complete_primary: bool  # feasible (and chart-only for Phase 2 / Hand)
    feasible_with_fallback: bool
    n_off_chart: int
    trajectories: dict[str, Trajectory4D]
    j_ops: float
    fuel_kg: float
    mean_delay_s: float
    delays_s: tuple[float, ...]


@dataclass(frozen=True)
class PolicySummary:
    """Aggregate report for one policy across a wave bank."""

    policy_name: str
    n_waves: int
    n_complete: int
    n_incomplete: int
    n_fallback_waves: int
    n_off_chart_flights: int
    branch_count: int | None
    # Metrics on this policy's complete waves
    mean_fuel_kg: float  # mean TOTAL fuel per wave (sum over the wave's flights)
    mean_delay_s: float
    p90_delay_s: float
    p95_delay_s: float
    max_delay_s: float
    # Upstream corridor reuse (excluding mandatory final join)
    upstream_occupied_cells: int
    upstream_concentration_hhi: float  # sum(p_c^2) over upstream occupancy; NaN if no footprint
    upstream_effective_cells: float  # 1 / HHI (lower = sharper corridors); NaN if no footprint
    n_scored: int = 0  # waves actually used for fuel/delay/footprint (paired set if given)
    mean_fuel_per_flight_kg: float = float("nan")  # fuel pooled over scored flights


def build_policy_eval(
    wave: ArrivalWave,
    trajectories: Mapping[str, Trajectory4D],
    sim: StrangetideSimulator,
    *,
    complete_primary: bool,
    feasible_with_fallback: bool,
    n_off_chart: int,
    j_ops: float,
) -> PolicyWaveEval:
    noms = sim.get_wave_nominals(wave)
    if complete_primary:
        missing = [f.flight_id for f in wave.flights if f.flight_id not in trajectories]
        if missing:
            raise ValueError(
                f"wave {wave.wave_id}: complete_primary=True but no trajectory for {missing}"
            )
    if not complete_primary:
        j_ops = float("nan")  # partial / fallback waves never enter paired J_ops
    if complete_primary and trajectories:
        fuel = float(sum(tr.fuel_kg for tr in trajectories.values()))
        delays = tuple(
            max(0.0, trajectories[f.flight_id].faf_time_s - noms[f.flight_id].t_nom_s)
            for f in wave.flights
            if f.flight_id in trajectories
        )
        mean_d = float(np.mean(delays)) if delays else 0.0
    else:
        fuel = float("nan")
        delays = ()
        mean_d = float("nan")
    return PolicyWaveEval(
        wave_id=wave.wave_id,
        complete_primary=complete_primary,
        feasible_with_fallback=feasible_with_fallback,
        n_off_chart=n_off_chart,
        trajectories=dict(trajectories),
        j_ops=j_ops,
        fuel_kg=fuel,
        mean_delay_s=mean_d,
        delays_s=delays,
    )


def summarize_policy(
    policy_name: str,
    evals: Sequence[PolicyWaveEval],
    env: TmaEnvironment,
    *,
    branch_count: int | None = None,
    paired_wave_ids: set[str] | None = None,
) -> PolicySummary:
    """Summarize policy performance.

    If ``paired_wave_ids`` is given, fuel/delay/footprint are computed on exactly that set;
    a ``ValueError`` is raised if any ID is absent from ``evals`` or not ``complete_primary``.
    ``mean_fuel_kg`` is the mean total fuel per wave; ``mean_fuel_per_flight_kg`` pools flights.
    """
    n_waves = len(evals)
    complete = [e for e in evals if e.complete_primary]
    n_complete = len(complete)
    n_incomplete = n_waves - n_complete
    n_fallback = sum(1 for e in evals if (not e.complete_primary) and e.feasible_with_fallback)
    n_off_chart = sum(e.n_off_chart for e in evals)

    if paired_wave_ids is None:
        scored = complete
    else:
        by_id = {e.wave_id: e for e in evals}
        bad = sorted(
            w for w in paired_wave_ids if w not in by_id or not by_id[w].complete_primary
        )
        if bad:
            raise ValueError(
                f"policy {policy_name!r}: paired waves missing or not complete_primary: {bad}"
            )
        scored = [e for e in complete if e.wave_id in paired_wave_ids]
    n_scored = len(scored)
    fuel_per_flight = float("nan")
    if scored:
        mean_fuel = float(np.mean([e.fuel_kg for e in scored]))
        n_fl = sum(len(e.trajectories) for e in scored)
        if n_fl:
            fuel_per_flight = float(sum(e.fuel_kg for e in scored) / n_fl)
        all_delays = np.array([d for e in scored for d in e.delays_s], dtype=float)
        mean_d = float(np.mean(all_delays)) if all_delays.size else 0.0
        p90_d = float(np.percentile(all_delays, 90)) if all_delays.size else 0.0
        p95_d = float(np.percentile(all_delays, 95)) if all_delays.size else 0.0
        max_d = float(np.max(all_delays)) if all_delays.size else 0.0

        # Upstream corridor reuse strictly excluding mandatory stabilized final segment
        exclude_nm = env.faf_gate.min_stabilized_nm + 0.5
        rho_up = sum(
            wave_occupancy(e.trajectories, env.grid, exclude_final_nm=exclude_nm, env=env)
            for e in scored
        ) / len(scored)
        occ_cells = int(np.sum(rho_up > 1e-6))
        total_up = float(np.sum(rho_up))
        if total_up > 0.0:
            p = rho_up[rho_up > 0.0] / total_up
            hhi = float(np.sum(p * p))
            eff = 1.0 / hhi if hhi > 0.0 else float("nan")
        else:
            hhi = eff = float("nan")  # no upstream footprint: undefined, not "concentrated"
    else:
        mean_fuel = mean_d = p90_d = p95_d = max_d = float("nan")
        occ_cells = 0
        hhi = eff = float("nan")

    return PolicySummary(
        policy_name=policy_name,
        n_waves=n_waves,
        n_complete=n_complete,
        n_incomplete=n_incomplete,
        n_fallback_waves=n_fallback,
        n_off_chart_flights=n_off_chart,
        branch_count=branch_count,
        mean_fuel_kg=mean_fuel,
        mean_delay_s=mean_d,
        p90_delay_s=p90_d,
        p95_delay_s=p95_d,
        max_delay_s=max_d,
        upstream_occupied_cells=occ_cells,
        upstream_concentration_hhi=hhi,
        upstream_effective_cells=eff,
        n_scored=n_scored,
        mean_fuel_per_flight_kg=fuel_per_flight,
    )
