"""Tests for the derivative-free chart polish (paired acceptance, geometry, validation)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from mountaincarve.chart import polish as pl
from mountaincarve.chart.extract import ChartBranch, ProcedureChart
from mountaincarve.inner.simulator import WaypointNode

ENV = SimpleNamespace(
    faf_gate=SimpleNamespace(min_stabilized_nm=4.0), keep_outs=(), vertical_sep_ft=1000.0
)


def _chart(a_x=-28.0, b_y=4.0):
    nodes = (
        WaypointNode(-40.0, 12.0, kind="IF"),
        WaypointNode(a_x, 10.0),
        WaypointNode(-16.0, b_y),
        WaypointNode(-8.0, 0.0),
        WaypointNode(0.0, 0.0),
    )
    br = ChartBranch("X_B0", "X", nodes, alt_profile_ft=(10e3, 8e3, 6e3, 4e3, 3e3))
    return ProcedureChart("c", (br,))


def _waves(*specs):
    return [
        SimpleNamespace(wave_id=wid, flights=[SimpleNamespace(entry_fix=fix)])
        for wid, fix in specs
    ]


def _install(monkeypatch, fn, calls=None, configs=None):
    def fake(wave, chart, env, sim, config=None):
        if calls is not None:
            calls.append(wave.wave_id)
        if configs is not None:
            configs.append(config)
        ok, cost = fn(wave.wave_id, chart.branches[0].nodes)
        return SimpleNamespace(wave_id=wave.wave_id, chart_only_feasible=ok, j_ops=cost)

    monkeypatch.setattr(pl, "solve_wave_on_chart", fake)


def test_unpaired_swap_of_hard_for_easy_wave_is_rejected(monkeypatch):
    def fn(wid, nodes):
        moved = nodes[1].x_nm > -28.0 + 1e-9
        if wid == "W1":  # hard wave, completes only at the original geometry
            return (not moved), 100.0
        return moved, 10.0  # easy wave, completes only after moving

    _install(monkeypatch, fn)
    res = pl.polish_chart(_chart(), _waves(("W1", "X"), ("W2", "X")), ENV, None, max_evals=30)
    assert res.initial_complete_wave_ids == ("W1",)
    assert res.final_complete_wave_ids == ("W1",)
    assert res.chart.branches[0].nodes[1].x_nm <= -28.0 + 1e-9
    assert res.final_mean_j_ops == pytest.approx(100.0)


def test_strict_superset_accepted(monkeypatch):
    def fn(wid, nodes):
        if wid == "W1":
            return True, 50.0
        return nodes[1].x_nm > -28.0 + 1e-9, 70.0

    _install(monkeypatch, fn)
    res = pl.polish_chart(_chart(), _waves(("W1", "X"), ("W2", "X")), ENV, None, max_evals=30)
    assert res.final_complete_wave_ids == ("W1", "W2")
    assert res.n_improvements >= 1


def test_rf_neighbours_not_perturbed_and_fields_carried():
    nodes = (
        WaypointNode(-50.0, 20.0, kind="IF"),
        WaypointNode(-40.0, 15.0),
        WaypointNode(-30.0, 12.0),
        WaypointNode(-24.0, 6.0, kind="RF", center_x_nm=-24.0, center_y_nm=12.0,
                     radius_nm=6.0, turn_left=False),
        WaypointNode(-15.0, 6.0),
        WaypointNode(-8.0, 0.0),
        WaypointNode(0.0, 0.0),
    )
    ch = ProcedureChart("c", (ChartBranch("X_B0", "X", nodes, alt_profile_ft=(1.0,) * 7),))
    assert pl._movable_nodes(ch) == [(0, 1)]
    moved = pl._perturb_node(ch, 0, 1, 1.0, -1.0)
    assert moved.branches[0].alt_profile_ft == (1.0,) * 7
    assert moved.branches[0].nodes[1].x_nm == -39.0


def test_candidates_adding_violations_are_rejected(monkeypatch):
    def fn(wid, nodes):  # prefers larger b.y, but b.y + 1.5 breaks the JOIN intercept limit
        return True, 100.0 - nodes[2].y_nm

    _install(monkeypatch, fn)
    res = pl.polish_chart(_chart(), _waves(("W1", "X")), ENV, None, max_evals=30)
    assert res.n_rejected_invalid >= 1
    assert res.chart.branches[0].nodes[2].y_nm <= 4.0 + 1.0  # 0.75/0.375 steps stay legal


def test_scoring_uses_given_config(monkeypatch):
    configs: list = []
    _install(monkeypatch, lambda wid, nodes: (True, 1.0), configs=configs)
    cfg = pl.ChartSequencerConfig(beam_width=3, cps=2)
    pl.polish_chart(_chart(), _waves(("W1", "X")), ENV, None, max_evals=3, config=cfg)
    assert configs and all(c is cfg for c in configs)
    configs.clear()
    pl.polish_chart(_chart(), _waves(("W1", "X")), ENV, None, max_evals=2,
                    turn_in_mode="turn_in_distance")
    assert configs[0].turn_in_mode == "turn_in_distance" and configs[0].beam_width == 2


def test_step_is_halved_after_a_fruitless_pass(monkeypatch):
    target = -28.4

    def fn(wid, nodes):
        return True, abs(nodes[1].x_nm - target) + 10.0

    _install(monkeypatch, fn)
    res = pl.polish_chart(_chart(), _waves(("W1", "X")), ENV, None, max_evals=40, step_nm=1.5)
    assert res.n_improvements >= 1
    assert res.final_mean_j_ops < 10.4 - 0.01
    assert res.final_step_nm < 1.5


def test_only_waves_on_edited_fix_are_resolved(monkeypatch):
    calls: list[str] = []
    _install(monkeypatch, lambda wid, nodes: (True, 1.0), calls=calls)
    pl.polish_chart(_chart(), _waves(("W1", "X"), ("W9", "Y")), ENV, None, max_evals=4)
    assert calls.count("W9") == 1  # solved once for the incumbent, then cached
    assert calls.count("W1") > 1
