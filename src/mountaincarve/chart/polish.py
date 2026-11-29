"""Optional derivative-free geometry polish for Phase 2 extracted charts (plan §4.2 step 3)."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

from mountaincarve.chart.extract import ChartBranch, ProcedureChart
from mountaincarve.chart.sequencer import ChartSequencerConfig, TurnInMode, solve_wave_on_chart
from mountaincarve.env import ArrivalWave, TmaEnvironment
from mountaincarve.inner.simulator import StrangetideSimulator, WaypointNode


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


def _score_chart(
    chart: ProcedureChart,
    waves: Sequence[ArrivalWave],
    env: TmaEnvironment,
    sim: StrangetideSimulator,
    cfg: ChartSequencerConfig,
) -> tuple[int, float]:
    """Primary: maximize complete chart-only waves; secondary: minimize mean J_ops."""
    complete = 0
    costs: list[float] = []
    for w in waves:
        sol = solve_wave_on_chart(w, chart, env, sim, config=cfg)
        if sol.chart_only_feasible:
            complete += 1
            costs.append(sol.j_ops)
    mean_j = float(np.mean(costs)) if costs else math.inf
    return complete, mean_j


def _perturb_node(
    chart: ProcedureChart, branch_idx: int, node_idx: int, dx_nm: float, dy_nm: float
) -> ProcedureChart:
    br = chart.branches[branch_idx]
    nd = br.nodes[node_idx]
    new_nd = WaypointNode(
        x_nm=nd.x_nm + dx_nm,
        y_nm=nd.y_nm + dy_nm,
        kind=nd.kind,
        center_x_nm=nd.center_x_nm,
        center_y_nm=nd.center_y_nm,
        radius_nm=nd.radius_nm,
        turn_left=nd.turn_left,
        ident=nd.ident,
    )
    new_nodes = br.nodes[:node_idx] + (new_nd,) + br.nodes[node_idx + 1 :]
    new_br = ChartBranch(
        branch_id=br.branch_id,
        entry_fix=br.entry_fix,
        nodes=new_nodes,
        support_count=br.support_count,
        wave_ids=br.wave_ids,
        median_delay_s=br.median_delay_s,
    )
    new_branches = chart.branches[:branch_idx] + (new_br,) + chart.branches[branch_idx + 1 :]
    return ProcedureChart(
        name=chart.name,
        branches=new_branches,
        transition_graph=chart.transition_graph,
        pruning_log=chart.pruning_log,
    )


def polish_chart(
    chart: ProcedureChart,
    waves: Sequence[ArrivalWave],
    env: TmaEnvironment,
    sim: StrangetideSimulator,
    *,
    max_evals: int = 20,
    step_nm: float = 1.5,
    turn_in_mode: TurnInMode = "turn_in_node",
) -> PolishResult:
    """Coordinate search over interior TF waypoint ``(x, y)`` coordinates."""
    cfg = ChartSequencerConfig(turn_in_mode=turn_in_mode, beam_width=2, cps=2)
    best_chart = chart
    init_comp, init_j = _score_chart(best_chart, waves, env, sim, cfg)
    best_comp, best_j = init_comp, init_j
    n_evals = 1
    n_impr = 0

    # Collect interior TF waypoints (skip index 0 = IF, and last 2 = JOIN, FAF)
    coords: list[tuple[int, int]] = []
    for bi, br in enumerate(best_chart.branches):
        for ni in range(1, max(1, len(br.nodes) - 2)):
            if br.nodes[ni].kind == "TF":
                coords.append((bi, ni))

    directions = ((step_nm, 0.0), (-step_nm, 0.0), (0.0, step_nm), (0.0, -step_nm))
    for bi, ni in coords:
        for dx, dy in directions:
            if n_evals >= max_evals:
                break
            cand = _perturb_node(best_chart, bi, ni, dx, dy)
            comp, j_ops = _score_chart(cand, waves, env, sim, cfg)
            n_evals += 1
            if (comp > best_comp) or (comp == best_comp and j_ops + 1e-3 < best_j):
                best_chart, best_comp, best_j = cand, comp, j_ops
                n_impr += 1
                break
        if n_evals >= max_evals:
            break

    return PolishResult(
        chart=best_chart,
        initial_complete_waves=init_comp,
        final_complete_waves=best_comp,
        initial_mean_j_ops=init_j,
        final_mean_j_ops=best_j,
        n_evals=n_evals,
        n_improvements=n_impr,
    )
