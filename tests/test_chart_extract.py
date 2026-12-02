"""Tests for chart extraction: clustering, centerline choice, fit validation, pruning."""

from __future__ import annotations

import math
from types import SimpleNamespace

import numpy as np
import pytest

from mountaincarve.chart import extract as ex
from mountaincarve.chart.extract import (
    ChartBranch,
    ProcedureChart,
    TransitionGraph,
)
from mountaincarve.env import Trajectory4D
from mountaincarve.grid import Grid3D
from mountaincarve.inner.simulator import WaypointNode, min_turn_radius_nm

GRID = Grid3D(
    x0=-60.0,
    y0=-40.0,
    cell_nm=2.0,
    nx=50,
    ny=40,
    z_edges=tuple(float(z) for z in range(0, 15000, 1000)),
)
ENV = SimpleNamespace(
    grid=GRID,
    faf_gate=SimpleNamespace(min_stabilized_nm=4.0),
    keep_outs=(),
    vertical_sep_ft=1000.0,
)


def polyline(vertices, n_per_seg=40):
    v = np.asarray(vertices, dtype=float)
    parts = [np.linspace(v[i], v[i + 1], n_per_seg, endpoint=False) for i in range(len(v) - 1)]
    return np.vstack([*parts, v[-1:]])


def traj(fid, vertices):
    xyz = polyline(vertices)
    return Trajectory4D(
        flight_id=fid,
        t_s=np.arange(len(xyz), dtype=float),
        xyz=xyz,
        cas_kt=np.full(len(xyz), 220.0),
        fuel_kg=0.0,
        faf_time_s=float(len(xyz)),
        n_tokens=0,
    )


def flow(y0=15.0, z0=10000.0):
    return [(-50.0, y0, z0), (-20.0, y0 * 0.6, 7000.0), (-8.0, 0.0, 4000.0), (0.0, 0.0, 3000.0)]


# --- RDP / min-leg ----------------------------------------------------------------------------


def test_rdp_keeps_collinear_out_and_back():
    pts = np.array([[0.0, 0.0], [10.0, 0.0], [4.0, 0.0]])
    out = ex._rdp_2d(pts, 1.8)
    assert len(out) == 3
    assert np.allclose(out[1], [10.0, 0.0])


def test_min_leg_two_point_path_is_lengthened_and_first_kept():
    out = ex._enforce_min_leg_length(np.array([[3.0, 4.0], [4.0, 4.0]]), 2.5)
    assert np.allclose(out[0], [3.0, 4.0])
    assert math.hypot(*(out[1] - out[0])) >= 2.5 - 1e-9


def test_min_leg_all_legs_satisfied_first_kept():
    pts = np.array([[0, 0], [1, 0], [2, 0], [5, 0], [5.5, 0], [9, 0.0]])
    out = ex._enforce_min_leg_length(pts, 2.5)
    assert np.allclose(out[0], pts[0])
    legs = np.hypot(*np.diff(out, axis=0).T)
    assert np.all(legs >= 2.5 - 1e-9)


# --- transition graph -------------------------------------------------------------------------


def test_transition_graph_fills_cells_between_sparse_samples():
    xyz = np.array([[-50.0, 0.0, 5500.0], [-10.0, 0.0, 5500.0]])  # 40 NM in two samples
    tg = TransitionGraph()
    seq = tg.add_trajectory(xyz, GRID)
    assert len(seq) >= 19
    assert all(abs(a[2] - b[2]) == 1 for a, b in zip(seq, seq[1:], strict=False))


def test_transition_graph_does_not_bridge_out_of_grid_gap():
    # Leaves grid through y > 40, re-enters: no edge may join the two sides.
    xyz = np.array([[-30.0, 30.0, 5500.0], [-30.0, 60.0, 5500.0], [-20.0, 60.0, 5500.0],
                    [-20.0, 30.0, 5500.0]])
    tg = TransitionGraph()
    tg.add_trajectory(xyz, GRID)
    for (a, b) in tg.edge_counts:
        assert abs(a[1] - b[1]) <= 1 and abs(a[2] - b[2]) <= 1
    assert tg.turn_counts  # in-grid runs still recorded


# --- clustering ---------------------------------------------------------------------------------


def _items(trajs):
    return [(f"W{i}", t, 0.0) for i, t in enumerate(trajs)]


def test_clustering_separates_flows_1000ft_apart_with_same_lateral_track():
    lo = traj("a", flow(z0=10000.0))
    hi = [(x, y, z + 1000.0) for x, y, z in flow(z0=10000.0)]
    hi = traj("b", hi)
    kept, over = ex._cluster_stream_with_overflow(_items([lo, hi]))
    assert len(kept) == 2 and not over
    same = traj("c", flow(z0=10000.0))
    kept2, _ = ex._cluster_stream_with_overflow(_items([lo, same]))
    assert len(kept2) == 1


def test_overflow_cluster_is_unassigned_not_merged():
    trajs = [traj(f"f{i}", flow(y0=y)) for i, y in enumerate([15, 15, 15, -15, -15, 30])]
    kept, over = ex._cluster_stream_with_overflow(_items(trajs), max_branches_per_stream=2)
    assert [len(c) for c in kept] == [3, 2]
    assert [len(c) for c in over] == [1]
    # the kept cluster means are not dragged: every member of kept[0] is a y0=15 flight
    assert {t.flight_id for _, t, _ in kept[0]} == {"f0", "f1", "f2"}

    tg = TransitionGraph()
    for t in trajs:
        tg.add_trajectory(t.xyz, GRID)
    by_stream = {"FIX": _items(trajs)}
    branches, unassigned, notes = ex._build_branches(
        by_stream, ENV, tg, None, max_branches_per_stream=2
    )
    assert len(branches) == 2
    assert [u.flight_id for u in unassigned] == ["f5"]
    assert any("unassigned" in n for n in notes)


# --- centerline from rho -----------------------------------------------------------------------


def test_centerline_is_observed_member_with_highest_rho():
    base = flow(y0=15.0)
    shifted = [(x, y + 1.5, z) for x, y, z in base]  # within tolerance, lateral offset
    t_a, t_b = traj("a", base), traj("b", shifted)
    rho = GRID.zeros()
    k = GRID.cell_index(t_b.xyz[:, 0], t_b.xyz[:, 1], t_b.xyz[:, 2])
    ok = k[:, 0] >= 0
    rho[k[ok, 0], k[ok, 1], k[ok, 2]] = 5.0
    cl = _items([t_a, t_b])
    assert ex._select_centerline(cl, GRID, rho, 6.75) == 1
    assert ex._select_centerline(cl, GRID, None, 6.75) in (0, 1)  # medoid fallback works

    tg = TransitionGraph()
    for t in (t_a, t_b):
        tg.add_trajectory(t.xyz, GRID)
    branches, _, _ = ex._build_branches({"FIX": cl}, ENV, tg, rho)
    br = branches[0]
    assert (br.nodes[0].x_nm, br.nodes[0].y_nm) == (t_b.xyz[0, 0], t_b.xyz[0, 1])  # not a mean
    assert br.alt_profile_ft is not None and len(br.alt_profile_ft) == len(br.nodes)
    assert br.alt_profile_ft[0] == pytest.approx(10000.0)
    assert br.alt_profile_ft[-1] == pytest.approx(3000.0)


def test_fit_consults_transition_graph_and_reports_support():
    t = traj("a", flow())
    tg_full = TransitionGraph()
    tg_full.add_trajectory(t.xyz, GRID)
    b_ok, _, notes_ok = ex._build_branches({"FIX": _items([t])}, ENV, tg_full, None)
    assert b_ok[0].transition_support >= 0.6
    assert b_ok[0].max_dev_nm <= 4.0
    assert not notes_ok

    b_bad, _, notes_bad = ex._build_branches({"FIX": _items([t])}, ENV, TransitionGraph(), None)
    assert b_bad[0].transition_support == 0.0
    assert any("fit below thresholds" in n for n in notes_bad)


# --- geometry limits ---------------------------------------------------------------------------


def _turn_deg(p0, p1, p2):
    a = math.atan2(p1[1] - p0[1], p1[0] - p0[0])
    b = math.atan2(p2[1] - p1[1], p2[0] - p1[0])
    return abs(math.degrees((b - a + math.pi) % (2 * math.pi) - math.pi))


def test_rf_radius_uses_280kt_rmin():
    xy = polyline([(-60.0, 0.0), (-40.0, 0.0), (-30.0, 25.0), (-30.0, 45.0)])
    nodes = ex._polyline_to_chart_nodes(xy, rdp_eps_nm=1.0, min_final_nm=4.0, rf_alt_ft=8000.0)
    rfs = [n for n in nodes if n.kind == "RF"]
    for n in rfs:
        assert n.radius_nm >= 1.25 * min_turn_radius_nm(280.0, alt_ft=8000.0) - 1e-9


def test_join_position_intercept_angle_and_min_legs():
    # Steep approach: straight from (-30, 25) to the old join would be a ~45+ degree intercept.
    xy = polyline([(-60.0, 25.0), (-30.0, 25.0), (-20.0, 20.0)])
    nodes = ex._polyline_to_chart_nodes(xy, rdp_eps_nm=1.0, min_final_nm=4.0, fit_rf=False)
    names = [n.ident for n in nodes]
    assert names[-2:] == ["JOIN", "FAF"]
    join = nodes[-2]
    assert join.x_nm == pytest.approx(-4.0)
    assert join.kind == "RF" and join.center_x_nm == pytest.approx(join.x_nm)
    assert join.center_y_nm == pytest.approx(join.radius_nm if join.turn_left else -join.radius_nm)
    pts = [(n.x_nm, n.y_nm) for n in nodes]
    assert join.y_nm == 0.0 and pts[-1] == (0.0, 0.0)
    legs = [math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(pts, pts[1:], strict=False)]
    assert min(legs[:-1]) >= ex.PROTO_MIN_LEG_NM - 1e-6


# --- replay-gated pruning ------------------------------------------------------------------------


def _chart():
    nodes = (WaypointNode(-40.0, 10.0, kind="IF"), WaypointNode(-5.5, 0.0), WaypointNode(0.0, 0.0))
    brs = (
        ChartBranch("X_B0", "X", nodes, support_count=20, wave_ids=("W0", "W1")),
        ChartBranch("X_B1", "X", nodes, support_count=1, wave_ids=("W2",)),
    )
    return ProcedureChart("c", brs)


def _sol(ok=True, cost=10.0, assigned=None):
    return SimpleNamespace(
        chart_only_feasible=ok, j_ops=cost, assigned_branches=assigned or {"f": "X_B0"}
    )


def _prune(chart, solve, **kw):
    waves = {w: SimpleNamespace(wave_id=w) for w in ("W0", "W1", "W2")}
    return ex._prune_rare_branches(
        chart,
        waves_by_id=waves,
        universe_wave_ids=["W0", "W1", "W2"],
        stream_totals={"X": 21},
        env=None,
        sim=None,
        config=SimpleNamespace(),
        solve=solve,
        rare_frac=0.15,
        max_degradation_frac=0.10,
        **kw,
    )


def test_prune_kept_when_no_baseline_replay_succeeds():
    chart, log = _prune(_chart(), lambda w, c, *a, **k: _sol(ok=False))
    assert chart.branch_count == 2
    assert log[0].reason == "kept: baseline replay inconclusive"
    assert not log[0].pruned


def test_prune_kept_when_one_wave_is_badly_degraded_despite_good_mean():
    def solve(w, c, *a, **k):
        reduced = c.branch_count == 1
        cost = 10.0
        if reduced and w.wave_id == "W2":
            cost = 20.0  # +100% on the only wave using B1
        if w.wave_id == "W2":
            return _sol(cost=cost, assigned={"f": "X_B1"})
        return _sol(cost=100.0)  # large waves unchanged -> mean degradation tiny

    chart, log = _prune(_chart(), solve)
    assert chart.branch_count == 2
    assert not log[0].pruned and "degraded" in log[0].reason
    assert log[0].worst_degradation_frac == pytest.approx(1.0)
    assert {r.wave_id for r in log[0].replays} == {"W2"}


def test_prune_success_and_affected_includes_waves_assigning_branch():
    def solve(w, c, *a, **k):
        if w.wave_id == "W0":  # not in B1.wave_ids but baseline assigns a flight to B1
            return _sol(assigned={"f": "X_B1"}, cost=10.0)
        if w.wave_id == "W2":
            return _sol(assigned={"f": "X_B1"}, cost=10.0)
        return _sol()

    chart, log = _prune(_chart(), solve)
    assert chart.branch_count == 1 and log[0].pruned
    assert set(log[0].affected_waves) == {"W0", "W2"}
    assert all(r.baseline_ok and r.reduced_ok for r in log[0].replays)


def test_prune_kept_when_reduced_replay_fails():
    def solve(w, c, *a, **k):
        return _sol(ok=c.branch_count == 2, assigned={"f": "X_B1"})

    chart, log = _prune(_chart(), solve)
    assert chart.branch_count == 2
    assert "infeasib" in log[0].reason
    assert any(r.reduced_ok is False for r in log[0].replays)


def test_prune_kept_when_no_affected_waves():
    nodes = _chart().branches[0].nodes
    chart = ProcedureChart(
        "c",
        (
            ChartBranch("X_B0", "X", nodes, support_count=20, wave_ids=("W0",)),
            ChartBranch("X_B1", "X", nodes, support_count=1, wave_ids=()),
        ),
    )
    out, log = _prune(chart, lambda w, c, *a, **k: _sol())
    assert out.branch_count == 2 and "no affected waves" in log[0].reason


def test_extract_chart_forwards_prune_config(monkeypatch):
    import mountaincarve.chart.sequencer as seq

    seen = []

    def fake_solve(w, chart, env, sim, config=None):
        seen.append(config)
        return _sol(ok=False)

    monkeypatch.setattr(seq, "solve_wave_on_chart", fake_solve)
    trajs = [traj("f0", flow(y0=15.0)), traj("f1", flow(y0=-15.0))]
    flights = [
        SimpleNamespace(flight_id="f0", entry_fix="X"),
        SimpleNamespace(flight_id="f1", entry_fix="X"),
    ]
    wave = SimpleNamespace(wave_id="W0", flights=flights)
    p1 = SimpleNamespace(
        waves=(wave,),
        feasible_wave_ids=("W0",),
        solutions={"W0": SimpleNamespace(trajectories={t.flight_id: t for t in trajs})},
        rho=GRID.zeros(),
    )
    sim = SimpleNamespace(
        get_wave_nominals=lambda w: {f.flight_id: SimpleNamespace(t_nom_s=0.0) for f in w.flights}
    )
    cfg = SimpleNamespace(marker="mine")
    chart = ex.extract_chart(p1, ENV, sim, rare_frac=1.1, prune_config=cfg)
    assert chart.branch_count == 2  # inconclusive baselines keep both
    assert seen and all(c is cfg for c in seen)
    assert all(d.reason.startswith("kept") for d in chart.pruning_log)
    assert chart.branches[0].alt_profile_ft is not None


def test_without_branch_carries_new_fields():
    c = ProcedureChart("c", _chart().branches, unassigned=(ex.UnassignedFlight("W", "f", "X"),),
                       validation=("note",))
    r = c.without_branch("X_B1")
    assert r.unassigned == c.unassigned and r.validation == ("note",)


def test_extract_chart_reports_validator_violations(monkeypatch):
    from mountaincarve.chart import validate as val

    seen = {}

    def fake_validate(chart, env, **kw):
        seen.update(kw)
        return [val.ChartViolation("X_B0", "min_leg", "too short")]

    monkeypatch.setattr(val, "validate_chart", fake_validate)
    trajs = [traj("f0", flow(y0=15.0))]
    wave = SimpleNamespace(wave_id="W0", flights=[SimpleNamespace(flight_id="f0", entry_fix="X")])
    p1 = SimpleNamespace(
        waves=(wave,),
        feasible_wave_ids=("W0",),
        solutions={"W0": SimpleNamespace(trajectories={t.flight_id: t for t in trajs})},
        rho=GRID.zeros(),
    )
    sim = SimpleNamespace(
        get_wave_nominals=lambda w: {f.flight_id: SimpleNamespace(t_nom_s=0.0) for f in w.flights}
    )
    chart = ex.extract_chart(p1, ENV, sim, replay_prune=False, max_cas_kt=250.0)
    assert "min_leg: X_B0: too short" in chart.validation
    assert seen["max_cas_kt"] == 250.0


def test_overflow_promotion_recovers_failed_wave_within_budget(monkeypatch):
    import mountaincarve.chart.sequencer as seq

    # 3 distinct clusters with max_branches_per_stream=2:
    # X_B0 (sup=3), X_B1 (sup=2), overflow X_B2 (sup=1).
    # Wave W1 fails unless X_B2 is present; X_B1 is redundant once X_B2 is present.
    trajs = [
        traj("f0", flow(y0=15.0)),
        traj("f1", flow(y0=15.0)),
        traj("f2", flow(y0=15.0)),
        traj("f3", flow(y0=-15.0)),
        traj("f4", flow(y0=-15.0)),
        traj("f5", flow(y0=30.0)),
    ]
    w0 = SimpleNamespace(
        wave_id="W0",
        flights=[SimpleNamespace(flight_id=f"f{i}", entry_fix="X") for i in range(5)],
    )
    w1 = SimpleNamespace(
        wave_id="W1",
        flights=[SimpleNamespace(flight_id="f5", entry_fix="X")],
    )
    p1 = SimpleNamespace(
        waves=(w0, w1),
        feasible_wave_ids=("W0", "W1"),
        solutions={
            "W0": SimpleNamespace(trajectories={f"f{i}": trajs[i] for i in range(5)}),
            "W1": SimpleNamespace(trajectories={"f5": trajs[5]}),
        },
        rho=GRID.zeros(),
    )
    sim = SimpleNamespace(
        get_wave_nominals=lambda w: {f.flight_id: SimpleNamespace(t_nom_s=0.0) for f in w.flights}
    )

    def fake_solve(w, chart, env, sim, config=None):
        ids = {b.branch_id for b in chart.branches}
        if w.wave_id == "W0":
            return _sol(ok="X_B0" in ids, cost=10.0, assigned={"f0": "X_B0"})
        return _sol(ok="X_B2" in ids, cost=10.0, assigned={"f5": "X_B2"})

    monkeypatch.setattr(seq, "solve_wave_on_chart", fake_solve)
    chart = ex.extract_chart(
        p1, ENV, sim, max_branches_per_stream=2, rare_frac=0.4, replay_prune=True
    )
    assert {b.branch_id for b in chart.branches} == {"X_B0", "X_B2"}
    assert len(chart.branches) <= 2
    assert not chart.unassigned


def test_enforce_branch_budget_preserves_wave_completion_and_support():
    nodes = _chart().branches[0].nodes
    chart = ProcedureChart(
        "c",
        (
            ChartBranch("X_B0", "X", nodes, support_count=10, wave_ids=("W0",)),
            ChartBranch("X_B1", "X", nodes, support_count=4, wave_ids=("W0",)),
            ChartBranch("X_B2", "X", nodes, support_count=1, wave_ids=("W1",)),
        ),
    )
    waves = {"W0": SimpleNamespace(wave_id="W0"), "W1": SimpleNamespace(wave_id="W1")}

    def solve(w, c, *a, **k):
        ids = {b.branch_id for b in c.branches}
        if w.wave_id == "W0":
            return _sol(ok="X_B0" in ids, cost=10.0, assigned={"f0": "X_B0"})
        return _sol(ok="X_B2" in ids, cost=10.0, assigned={"f1": "X_B2"})

    trimmed, log, broken = ex._enforce_branch_budget(
        chart,
        max_branches_per_stream=2,
        waves_by_id=waves,
        universe_wave_ids=["W0", "W1"],
        env=None,
        sim=None,
        config=SimpleNamespace(),
        solve=solve,
    )
    assert {b.branch_id for b in trimmed.branches} == {"X_B0", "X_B2"}
    assert not broken
    assert len(log) == 1 and log[0].branch_id == "X_B1" and log[0].pruned


def test_select_centerline_rejects_bent_outlier_even_with_higher_rho():
    # 4 flights on the main trunk + 1 bent outlier 3 NM away; outlier has higher rho
    trunk_pts = flow(y0=15.0)
    bent_pts = [(-50.0, 15.0, 10000.0), (-25.0, 22.0, 7500.0), (-8.0, 0.0, 4000.0), (0.0, 0.0, 3000.0)]
    trajs = [traj(f"t{i}", trunk_pts) for i in range(4)] + [traj("out", bent_pts)]
    rho = GRID.zeros()
    k = GRID.cell_index(trajs[-1].xyz[:, 0], trajs[-1].xyz[:, 1], trajs[-1].xyz[:, 2])
    ok = k[:, 0] >= 0
    rho[k[ok, 0], k[ok, 1], k[ok, 2]] = 10.0
    idx = ex._select_centerline(_items(trajs), GRID, rho, 6.75)
    assert idx in (0, 1, 2, 3)


def test_multi_entry_feeder_creates_shared_merge_fix_on_trunk():
    # Two entry points ~8.6 NM apart converging onto the same valid trunk
    t_main = traj(
        "m0",
        [(-45.0, -25.0, 10000.0), (-25.0, -14.0, 7500.0), (-8.0, -2.0, 4000.0), (-4.0, 0.0, 3500.0), (0.0, 0.0, 3000.0)],
    )
    t_feed = traj(
        "f0",
        [(-50.0, -18.0, 10000.0), (-25.0, -14.0, 7500.0), (-8.0, -2.0, 4000.0), (-4.0, 0.0, 3500.0), (0.0, 0.0, 3000.0)],
    )
    tg = TransitionGraph()
    for t in (t_main, t_feed):
        tg.add_trajectory(t.xyz, GRID)
    cl = _items([t_main, t_main, t_feed])
    trunk, _ = ex._fit_cluster_branch(
        "NW",
        "NW_B0",
        cl,
        0,
        ENV,
        tg,
        join_stations={("W0", "m0"): 4.0},
        rdp_eps_nm=1.8,
        fit_rf=True,
        min_final_nm=4.0,
        max_cas_kt=280.0,
        max_dev_nm=4.0,
        min_transition_support=0.6,
        min_turn_support=0.5,
    )
    out = ex._add_multi_entry_feeders(
        [trunk],
        {"NW_B0": cl},
        {},
        ENV,
        tg,
        None,
        6.75,
        entry_capture_nm=6.0,
    )
    assert len(out) == 2
    ids = {b.branch_id for b in out}
    assert ids == {"NW_B0", "NW_B0F"}
    # Both branches share the exact merge waypoint and downstream trunk nodes
    shared_idents = {n.ident for n in out[0].nodes} & {n.ident for n in out[1].nodes}
    assert any("_M" in ident for ident in shared_idents)


def test_deconflict_crossing_altitudes_resolves_violation_and_sets_windows():
    from mountaincarve.chart.validate import validate_chart
    from mountaincarve.frame import FafFrame
    from mountaincarve.inner.simulator import nodes_to_flight_plan

    # Two branches crossing at (-15, 0) at nearly identical altitude (~8000 ft)
    b0 = ChartBranch(
        "NW_B0",
        "NW",
        (
            WaypointNode(-30.0, 10.0, "IF", ident="NW0"),
            WaypointNode(-15.0, -5.0, "TF", ident="NW1"),
            WaypointNode(-4.0, 0.0, "TF", ident="JOIN"),
            WaypointNode(0.0, 0.0, "TF", ident="FAF"),
        ),
        support_count=10,
        alt_profile_ft=(12000.0, 7500.0, 4000.0, 3000.0),
    )
    b1 = ChartBranch(
        "SW_B0",
        "SW",
        (
            WaypointNode(-30.0, -10.0, "IF", ident="SW0"),
            WaypointNode(-15.0, 5.0, "TF", ident="SW1"),
            WaypointNode(-4.0, 0.0, "TF", ident="JOIN"),
            WaypointNode(0.0, 0.0, "TF", ident="FAF"),
        ),
        support_count=2,
        alt_profile_ft=(12000.0, 7600.0, 4000.0, 3000.0),
    )
    chart = ProcedureChart("cross_test", (b0, b1))
    before = [v for v in validate_chart(chart, ENV) if v.kind == "crossing_altitude"]
    assert len(before) >= 1

    fixed = ex.deconflict_crossing_altitudes(chart, ENV)
    after = [v for v in validate_chart(fixed, ENV) if v.kind == "crossing_altitude"]
    assert after == []
    assert not any(m.startswith("crossing_altitude:") for m in fixed.validation)
    # At least one waypoint now carries an explicit altitude window compiled into FlightPlan
    constrained = [
        nd for br in fixed.branches for nd in br.nodes if nd.alt_min_ft is not None or nd.alt_max_ft is not None
    ]
    assert len(constrained) >= 1
    frame = FafFrame(faf_lat=32.9, faf_lon=-97.04, runway_heading_deg=180.0)
    assert any(
        leg.altitude is not None
        for br in fixed.branches
        for leg in nodes_to_flight_plan(br.nodes, frame, plan_id="test_aw").legs
    )


def test_deconflict_preserves_monotonicity_and_entry_floor_cap():
    """Never create upstream alt_max_ft < downstream alt_min_ft or floors above max_alt_min_ft."""
    # Case 1: Existing downstream alt_min_ft=7000 must prevent pushing an upstream node down to <= 4500
    br = ChartBranch(
        "SE_B0",
        "SE",
        (
            WaypointNode(25.0, 20.0, "IF", ident="SE0"),
            WaypointNode(0.0, 10.0, "TF", ident="SE1"),
            WaypointNode(-8.0, 4.0, "TF", ident="TAN", alt_min_ft=7000.0),
            WaypointNode(-4.0, 0.0, "TF", ident="JOIN"),
            WaypointNode(0.0, 0.0, "TF", ident="FAF"),
        ),
        support_count=3,
        alt_profile_ft=(15000.0, 8000.0, 7000.0, 4000.0, 3100.0),
    )
    res = ex._nudge_branch_altitude(br, 26.9, 0.0, 10.0, -3500.0, ENV)
    if res is not None:
        upd, _ = res
        # Verify global monotonicity: every upstream max >= every downstream min
        for i_up in range(len(upd.nodes)):
            if upd.nodes[i_up].alt_max_ft is None:
                continue
            for j_dn in range(i_up, len(upd.nodes)):
                if upd.nodes[j_dn].alt_min_ft is not None:
                    assert upd.nodes[i_up].alt_max_ft >= upd.nodes[j_dn].alt_min_ft

    # Case 2: Near-entry crossing at 15,000 ft must never set alt_min_ft above max_alt_min_ft (8,500 ft)
    s0 = ChartBranch(
        "SW_B0",
        "SW",
        (
            WaypointNode(30.3, -22.9, "IF", ident="SW0"),
            WaypointNode(-5.6, -8.2, "TF", ident="TAN"),
            WaypointNode(-4.0, 0.0, "TF", ident="JOIN"),
            WaypointNode(0.0, 0.0, "TF", ident="FAF"),
        ),
        support_count=10,
        alt_profile_ft=(15000.0, 6000.0, 3800.0, 3100.0),
    )
    s1 = ChartBranch(
        "SW_B1",
        "SW",
        (
            WaypointNode(30.6, -22.6, "IF", ident="SW1"),
            WaypointNode(6.0, -22.0, "TF", ident="SW1A"),
            WaypointNode(-5.6, -8.2, "TF", ident="TAN"),
            WaypointNode(-4.0, 0.0, "TF", ident="JOIN"),
            WaypointNode(0.0, 0.0, "TF", ident="FAF"),
        ),
        support_count=5,
        alt_profile_ft=(15000.0, 12000.0, 6000.0, 3800.0, 3100.0),
    )
    fixed = ex.deconflict_crossing_altitudes(ProcedureChart("near_entry", (s0, s1)), ENV)
    for b in fixed.branches:
        for nd in b.nodes:
            if nd.alt_min_ft is not None:
                assert nd.alt_min_ft <= 8_500.0 + 1e-6




