"""Optional derivative-free geometry polish for Phase 2 extracted charts (plan §4.2 step 3)."""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, replace

import numpy as np

from mountaincarve.chart.extract import ChartBranch, ProcedureChart
from mountaincarve.chart.sequencer import ChartSequencerConfig, TurnInMode, solve_wave_on_chart
from mountaincarve.chart.validate import validate_branch
from mountaincarve.env import ArrivalWave, TmaEnvironment, env_same_runway
from mountaincarve.inner.simulator import StrangetideSimulator

COST_TOL = 1e-3

# Per-wave outcome: wave_id -> J_ops when chart-only feasible, None otherwise.
_WaveCosts = dict[str, float | None]


@dataclass(frozen=True)
class PolishResult:
    """Result of Phase 2 derivative-free coordinate polish."""

    chart: ProcedureChart
    initial_complete_waves: int
    final_complete_waves: int
    initial_mean_j_ops: float
    final_mean_j_ops: float
    n_evals: int
    n_improvements: int
    initial_complete_wave_ids: tuple[str, ...] = ()
    final_complete_wave_ids: tuple[str, ...] = ()
    n_rejected_invalid: int = 0
    final_step_nm: float = math.nan


def _solve_waves(
    chart: ProcedureChart,
    waves: Sequence[ArrivalWave],
    env: TmaEnvironment,
    sim: StrangetideSimulator,
    cfg: ChartSequencerConfig,
) -> _WaveCosts:
    out: _WaveCosts = {}
    for w in waves:
        sol = solve_wave_on_chart(w, chart, env, sim, config=cfg)
        out[w.wave_id] = float(sol.j_ops) if sol.chart_only_feasible else None
    return out


def _complete(costs: _WaveCosts) -> dict[str, float]:
    return {wid: c for wid, c in costs.items() if c is not None}


def _mean(vals: Sequence[float]) -> float:
    return float(np.mean(vals)) if len(vals) else math.inf


def _is_improvement(cand: _WaveCosts, inc: _WaveCosts) -> bool:
    """Paired acceptance: complete set must be a superset; equal sets need lower mean cost."""
    c, i = _complete(cand), _complete(inc)
    if not set(i) <= set(c):
        return False
    if len(c) > len(i):
        return True
    return _mean([c[w] for w in i]) + COST_TOL < _mean(list(i.values()))


def _perturb_node(
    chart: ProcedureChart, branch_idx: int, node_idx: int, dx_nm: float, dy_nm: float
) -> ProcedureChart:
    br = chart.branches[branch_idx]
    nd = br.nodes[node_idx]
    new_nd = replace(nd, x_nm=nd.x_nm + dx_nm, y_nm=nd.y_nm + dy_nm)
    new_nodes = br.nodes[:node_idx] + (new_nd,) + br.nodes[node_idx + 1 :]
    new_br = replace(br, nodes=new_nodes)
    return replace(
        chart, branches=chart.branches[:branch_idx] + (new_br,) + chart.branches[branch_idx + 1 :]
    )


def _movable_nodes(chart: ProcedureChart) -> list[tuple[int, int]]:
    """Interior TF nodes (not IF/JOIN/FAF) that are not adjacent to an RF arc."""
    coords: list[tuple[int, int]] = []
    for bi, br in enumerate(chart.branches):
        for ni in range(1, max(1, len(br.nodes) - 2)):
            if br.nodes[ni].kind != "TF":
                continue
            if br.nodes[ni - 1].kind == "RF" or br.nodes[ni + 1].kind == "RF":
                continue  # the arc is fitted to this node's position; moving it breaks the fillet
            coords.append((bi, ni))
    return coords


def _violation_counts(branch: ChartBranch, env: TmaEnvironment, max_cas_kt: float) -> Counter[str]:
    return Counter(v.kind for v in validate_branch(branch, env, max_cas_kt=max_cas_kt))


def polish_chart(
    chart: ProcedureChart,
    waves: Sequence[ArrivalWave],
    env: TmaEnvironment,
    sim: StrangetideSimulator,
    *,
    max_evals: int = 20,
    step_nm: float = 1.5,
    turn_in_mode: TurnInMode = "turn_in_node",
    config: ChartSequencerConfig | None = None,
    min_step_nm: float = 0.25,
    max_cas_kt: float = 280.0,
) -> PolishResult:
    """Coordinate search over interior TF waypoint ``(x, y)`` coordinates.

    A candidate is accepted only if it completes every wave the incumbent completes (and either
    more waves, or the same waves at lower mean ``J_ops``) and introduces no new geometry
    violation on the edited branch. After a pass with no accepted move the step is halved until
    ``min_step_nm`` or the ``max_evals`` budget is reached. ``config`` is the sequencer setting
    used for scoring (default: beam 2, cps 2, with ``turn_in_mode``).
    """
    cfg = config or ChartSequencerConfig(turn_in_mode=turn_in_mode, beam_width=2, cps=2)
    best_chart = chart
    best = _solve_waves(best_chart, waves, env, sim, cfg)
    init = dict(best)
    n_evals = 1
    n_impr = 0
    n_rejected = 0

    coords = _movable_nodes(best_chart)
    step = float(step_nm)
    while coords and step >= min_step_nm - 1e-12 and n_evals < max_evals:
        improved = False
        for bi, ni in coords:
            for ddx, ddy in ((1.0, 0.0), (-1.0, 0.0), (0.0, 1.0), (0.0, -1.0)):
                if n_evals >= max_evals:
                    break
                cand = _perturb_node(best_chart, bi, ni, ddx * step, ddy * step)
                old_br, new_br = best_chart.branches[bi], cand.branches[bi]
                old_v = _violation_counts(old_br, env, max_cas_kt)
                new_v = _violation_counts(new_br, env, max_cas_kt)
                if any(new_v[k] > old_v[k] for k in new_v):
                    n_rejected += 1
                    continue
                # Only waves with a flight on the edited entry fix (and runway) can change.
                affected = [
                    w
                    for w in waves
                    if any(
                        f.entry_fix == new_br.entry_fix
                        and (not new_br.runway or env_same_runway(env, f.runway, new_br.runway))
                        for f in w.flights
                    )
                ]
                cand_costs = dict(best)
                cand_costs.update(_solve_waves(cand, affected, env, sim, cfg))
                n_evals += 1
                if _is_improvement(cand_costs, best):
                    best_chart, best = cand, cand_costs
                    n_impr += 1
                    improved = True
        if not improved:
            step /= 2.0

    ci, cb = _complete(init), _complete(best)
    return PolishResult(
        chart=best_chart,
        initial_complete_waves=len(ci),
        final_complete_waves=len(cb),
        initial_mean_j_ops=_mean(list(ci.values())),
        final_mean_j_ops=_mean(list(cb.values())),
        n_evals=n_evals,
        n_improvements=n_impr,
        initial_complete_wave_ids=tuple(sorted(ci)),
        final_complete_wave_ids=tuple(sorted(cb)),
        n_rejected_invalid=n_rejected,
        final_step_nm=step,
    )
