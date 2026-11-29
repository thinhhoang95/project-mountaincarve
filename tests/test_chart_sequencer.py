"""Chart-only sequencer: lever geometry, audit trail, beam bookkeeping (H04, M03, H9, M14)."""

from __future__ import annotations

import math
from collections.abc import Sequence
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from mountaincarve.adsb.waves import make_kdfw_18r_env
from mountaincarve.chart import sequencer as seq
from mountaincarve.chart.extract import ChartBranch, ProcedureChart
from mountaincarve.chart.sequencer import (
    CHART_CAS_OPTIONS_KT,
    ChartSequencerConfig,
    build_hand_designed_merge_chart,
    chart_levers_for_flight,
    solve_wave_on_chart,
)
from mountaincarve.chart.validate import validate_branch, validate_chart
from mountaincarve.env import ArrivalFlight, ArrivalWave, Trajectory4D, check_faf_gate
from mountaincarve.inner.simulator import NominalFlightInfo, WaypointNode

ENV = make_kdfw_18r_env()


def _tf(x: float, y: float, ident: str) -> WaypointNode:
    return WaypointNode(x, y, kind="TF", ident=ident)


def _flight(fid: str, x: float, y: float, t0: float = 0.0, fix: str = "NW") -> ArrivalFlight:
    return ArrivalFlight(fid, fix, t0, x, y, 12_000.0, 250.0)


def _rf_chart() -> ChartBranch:
    """IF -> F1 -> T (tangent) -> R (RF arc, left 45 deg) -> INT -> JOIN -> FAF."""
    r = 5.0
    cx, cy = -28.0, -20.0  # centre above the tangent point T=(-28,-25) (left turn)
    ang = math.radians(-45.0)
    rx, ry = cx + r * math.cos(ang), cy + r * math.sin(ang)
    nodes = (
        WaypointNode(-45.0, -25.0, kind="IF", ident="IF0"),
        _tf(-35.0, -25.0, "F1"),
        _tf(-28.0, -25.0, "T"),
        WaypointNode(
            rx, ry, kind="RF", center_x_nm=cx, center_y_nm=cy, radius_nm=r, turn_left=True,
            ident="R",
        ),
        _tf(-8.0 - 5.0 * math.sqrt(3.0), -5.0, "INT"),
        _tf(-8.0, 0.0, "JOIN"),
        _tf(0.0, 0.0, "FAF"),
    )
    return ChartBranch("RF_B", "NW", nodes)


def _cfg(mode: str = "turn_in_node", **kw: object) -> ChartSequencerConfig:
    return ChartSequencerConfig(turn_in_mode=mode, **kw)  # type: ignore[arg-type]


def _rf_preserved(branch: ChartBranch, nodes: tuple[WaypointNode, ...]) -> bool:
    """Every RF node in ``nodes`` is preceded by its charted tangent TF node."""
    by_ident = {n.ident: i for i, n in enumerate(branch.nodes)}
    for prev, nd in zip(nodes, nodes[1:], strict=False):
        if nd.kind == "RF":
            ci = by_ident[nd.ident]
            if branch.nodes[ci - 1].ident != prev.ident or nd != branch.nodes[ci]:
                return False
    return True


# ---------------------------------------------------------------------------
# Lever geometry
# ---------------------------------------------------------------------------


def test_entry_capture_gates_branches() -> None:
    br = _rf_chart()
    near = _flight("n", -45.0 + 3.0, -25.0)
    far = _flight("f", -45.0 + 8.0, -25.0)
    assert chart_levers_for_flight(near, [br], _cfg())
    assert chart_levers_for_flight(far, [br], _cfg()) == []
    assert chart_levers_for_flight(far, [br], _cfg(entry_capture_nm=9.0))


def test_entry_connector_replaces_if_and_records_offset() -> None:
    br = _rf_chart()
    fl = _flight("n", -43.0, -24.0)
    levers = chart_levers_for_flight(fl, [br], _cfg("turn_in_distance"))
    assert levers
    off = math.hypot(2.0, 1.0)
    for lv, nodes in levers:
        assert nodes[0].ident == "ENTRY"
        assert (nodes[0].x_nm, nodes[0].y_nm) == (-43.0, -24.0)
        assert nodes[1].ident == "F1"  # first charted fix after the IF; IF itself is dropped
        assert "IF0" not in [n.ident for n in nodes]
        assert lv.entry_offset_nm == pytest.approx(off)
        assert nodes[-1].ident == "FAF" and nodes[-2].ident == "JOIN"
        assert nodes[-3].ident in ("INT",)


def test_node_mode_offers_turn_ins_and_preserves_rf() -> None:
    br = _rf_chart()
    fl = _flight("n", -44.0, -25.0)
    levers = chart_levers_for_flight(fl, [br], _cfg("turn_in_node"))
    kinds = {(lv.kind, lv.turn_in_node) for lv, _ in levers}
    # anchor = INT (idx 4); R (idx 3) is the charted leg into INT (no-op); F1, T are turn-ins
    assert kinds == {("full", ""), ("node", "F1"), ("node", "T")}
    assert len(levers) == 3 * len(CHART_CAS_OPTIONS_KT)
    for _lv, nodes in levers:
        assert _rf_preserved(br, nodes)
    full = next(n for lv, n in levers if lv.kind == "full")
    assert [n.ident for n in full] == ["ENTRY", "F1", "T", "R", "INT", "JOIN", "FAF"]
    t_route = next(n for lv, n in levers if lv.turn_in_node == "T")
    assert [n.ident for n in t_route] == ["ENTRY", "F1", "T", "INT", "JOIN", "FAF"]
    # T is a TF point (arc not entered): the arc is skipped, not replaced by a chord node
    assert all(n.kind != "RF" for n in t_route)


def test_node_turn_in_at_rf_end_only_after_full_arc() -> None:
    # IF F0 F1 T R INT JOIN FAF with an extra upstream node: anchor INT, R is the no-op leg
    br = _rf_chart()
    nodes = (br.nodes[0], _tf(-40.0, -25.0, "F0"), *br.nodes[1:])
    br2 = ChartBranch("RF2", "NW", nodes)
    levers = chart_levers_for_flight(_flight("n", -44.0, -25.0), [br2], _cfg("turn_in_node"))
    for _lv, route in levers:
        for i, nd in enumerate(route):
            if nd.kind == "RF":
                assert route[i - 1].ident == "T"  # arc flown from its tangent point


def test_anchor_before_rf_end_never_chords_the_arc() -> None:
    br = _rf_chart()
    # JOIN follows the RF end directly: the anchor must be the tangent point T, not R
    nodes = (*br.nodes[:4], _tf(-8.0, 0.0, "JOIN"), _tf(0.0, 0.0, "FAF"))
    nodes = (nodes[0], _tf(-40.0, -25.0, "F0"), *nodes[1:])
    b = ChartBranch("RF3", "NW", nodes)
    levers = chart_levers_for_flight(_flight("n", -44.0, -25.0), [b], _cfg("turn_in_node"))
    assert levers
    for _lv, route in levers:
        assert _rf_preserved(b, route)
        if len(route) < len(nodes) + 0:  # a turn-in route still flies T -> R -> JOIN
            assert [n.ident for n in route[-4:]] == ["T", "R", "JOIN", "FAF"]


def test_distance_mode_designated_leg_and_exact_prefix() -> None:
    br = _rf_chart()
    fl = _flight("n", -44.0, -25.0)
    levers = chart_levers_for_flight(fl, [br], _cfg("turn_in_distance"))
    dist = [(lv, n) for lv, n in levers if lv.kind == "distance"]
    assert {lv.turn_in_fraction for lv, _ in dist} == {0.25, 0.5, 0.75}
    assert {lv.turn_in_leg for lv, _ in dist} == {"F1->T"}  # longest TF leg, not the connector/RF
    assert all(lv.kind in ("full", "distance") for lv, _ in levers)
    for lv, nodes in dist:
        ident = [n.ident for n in nodes]
        assert ident == ["ENTRY", "F1", "TURNIN", "INT", "JOIN", "FAF"]
        turn = nodes[2]
        f = lv.turn_in_fraction
        assert f is not None
        assert turn.x_nm == pytest.approx(-35.0 + f * 7.0)
        assert turn.y_nm == pytest.approx(-25.0)
        assert _rf_preserved(br, nodes)
        # direct to the charted intercept fix, never to JOIN
        assert nodes[3].ident == "INT"


def test_distance_mode_falls_back_to_node_levers_without_tf_leg() -> None:
    nodes = (
        WaypointNode(-45.0, -25.0, kind="IF", ident="IF0"),
        _tf(-35.0, -25.0, "T"),
        WaypointNode(
            -31.0, -22.0, kind="RF", center_x_nm=-35.0, center_y_nm=-20.0, radius_nm=5.0,
            turn_left=True, ident="R",
        ),
        _tf(-8.0 - 5.0 * math.sqrt(3.0), -5.0, "INT"),
        _tf(-8.0, 0.0, "JOIN"),
        _tf(0.0, 0.0, "FAF"),
    )
    br = ChartBranch("FB", "NW", nodes)
    fl = _flight("n", -44.0, -25.0)
    dist = chart_levers_for_flight(fl, [br], _cfg("turn_in_distance"))
    node = chart_levers_for_flight(fl, [br], _cfg("turn_in_node"))
    assert {lv.kind for lv, _ in dist} == {lv.kind for lv, _ in node} == {"full", "node"}


def test_turn_in_limits_suppress_illegal_levers() -> None:
    br = _rf_chart()
    fl = _flight("n", -44.0, -25.0)
    # JOIN meets final at ~30 deg here; a 10 deg limit suppresses every turn-in
    only_full = chart_levers_for_flight(fl, [br], _cfg(max_join_angle_deg=10.0))
    assert {lv.kind for lv, _ in only_full} == {"full"}
    # A tiny intercept-turn limit suppresses turn-ins that bend sharply at INT
    tight = chart_levers_for_flight(fl, [br], _cfg(max_intercept_turn_deg=1.0))
    assert {lv.kind for lv, _ in tight} == {"full"}


def test_hand_chart_has_no_intermediate_turn_in_points() -> None:
    env = ENV
    w = ArrivalWave(
        "w",
        (_flight("a", -40.0, -30.0, fix="NW"), _flight("b", 25.0, -40.0, fix="SW")),
    )
    chart = build_hand_designed_merge_chart([w], env)
    for fl in w.flights:
        for mode in ("turn_in_node", "turn_in_distance"):
            lv = chart_levers_for_flight(fl, chart.branches_for(fl.entry_fix), _cfg(mode))
            assert {x.kind for x, _ in lv} == {"full"}
            assert len(lv) == 2 * len(CHART_CAS_OPTIONS_KT)  # NOM + EXT branches


def _track_changes_deg(pts: list[tuple[float, float]]) -> list[float]:
    hd = [
        math.degrees(math.atan2(b[1] - a[1], b[0] - a[0]))
        for a, b in zip(pts[:-1], pts[1:], strict=True)
    ]
    return [abs((h1 - h0 + 180.0) % 360.0 - 180.0) for h0, h1 in zip(hd[:-1], hd[1:], strict=True)]


@pytest.mark.parametrize(
    ("ex", "ey"),
    [(-22.1, -30.9), (-40.0, -30.0), (-38.0, 0.0), (-30.0, 4.0), (-17.0, -34.0)],
)
def test_hand_chart_upstream_bypass_is_ahead_of_entry(ex: float, ey: float) -> None:
    """The bypass used to put its dogleg fix behind the entry (~170 deg reversal, unflyable)."""
    w = ArrivalWave("w", (_flight("a", ex, ey, fix="NW"),))
    chart = build_hand_designed_merge_chart([w], ENV)
    nom, ext = chart.branches_for("NW")
    assert (nom.branch_id, ext.branch_id) == ("NW_NOM", "NW_EXT")
    pts = [(n.x_nm, n.y_nm) for n in ext.nodes]
    (x0, y0), (x1, y1), (x2, y2) = pts[0], pts[1], pts[2]
    # the dogleg fix makes progress along the IF -> intercept chord and is off the chord
    chord = (x2 - x0, y2 - y0)
    clen = math.hypot(*chord)
    along = ((x1 - x0) * chord[0] + (y1 - y0) * chord[1]) / clen
    cross = abs((x1 - x0) * chord[1] - (y1 - y0) * chord[0]) / clen
    assert 0.25 * clen < along < 0.75 * clen
    assert 1.0 < cross <= seq.HAND_BYPASS_OFFSET_NM + 1e-9
    # first leg is within 45 deg of the chord; no interior track change is a reversal
    first = math.degrees(math.atan2(y1 - y0, x1 - x0))
    chord_deg = math.degrees(math.atan2(chord[1], chord[0]))
    assert abs((first - chord_deg + 180.0) % 360.0 - 180.0) < 45.0
    assert max(_track_changes_deg(pts)) < 90.0
    # the bypass is a path stretch: longer than the nominal branch, by a bounded amount
    def _len(b: ChartBranch) -> float:
        q = [(n.x_nm, n.y_nm) for n in b.nodes]
        return sum(math.dist(a, c) for a, c in zip(q[:-1], q[1:], strict=True))

    assert 1.5 < _len(ext) - _len(nom) < 15.0
    assert not [v for v in validate_branch(ext, ENV) if v.kind == "keep_out"]


def test_hand_chart_bypass_side_avoids_keep_out() -> None:
    """Offset is away from the FAF unless that side enters a keep-out (east departures, y >= 7)."""
    west = build_hand_designed_merge_chart(
        [ArrivalWave("w", (_flight("a", -22.1, -30.9, fix="NW"),))], ENV
    ).branches_for("NW")[1]
    d1 = west.nodes[1]
    mid = (0.5 * (west.nodes[0].x_nm + west.nodes[2].x_nm),
           0.5 * (west.nodes[0].y_nm + west.nodes[2].y_nm))
    assert math.hypot(d1.x_nm, d1.y_nm) > math.hypot(*mid)  # away from the FAF
    # straight-in entry: the away side would put the fix at y ~ 7.7 inside the keep-out
    straight = build_hand_designed_merge_chart(
        [ArrivalWave("w", (_flight("a", -38.0, 0.0, fix="NW"),))], ENV
    ).branches_for("NW")[1]
    assert straight.nodes[1].y_nm < 0.0
    assert not [v for v in validate_branch(straight, ENV) if v.kind == "keep_out"]


def test_hand_chart_carries_validator_findings() -> None:
    """The hand chart is validated like an extracted chart (no altitude profile -> crossings)."""
    w = ArrivalWave(
        "w", (_flight("a", -22.1, -30.9, fix="NW"), _flight("b", 29.0, -24.6, fix="SW"))
    )
    chart = build_hand_designed_merge_chart([w], ENV)
    expect = tuple(f"{v.kind}: {v.branch_id}: {v.detail}" for v in validate_chart(chart, ENV))
    assert chart.validation == expect
    assert any(v.startswith("crossing_altitude") for v in chart.validation)
    assert not any(v.startswith("keep_out") for v in chart.validation)


def test_unknown_turn_in_mode_raises() -> None:
    br = _rf_chart()
    with pytest.raises(ValueError):
        chart_levers_for_flight(_flight("n", -44.0, -25.0), [br], _cfg("bogus"))
    with pytest.raises(ValueError):
        solve_wave_on_chart(
            ArrivalWave("w", (_flight("n", -44.0, -25.0),)),
            ProcedureChart("c", (br,)),
            ENV,
            _FakeSim(),  # type: ignore[arg-type]
            config=_cfg("bogus"),
        )


# ---------------------------------------------------------------------------
# Fake kinematic simulator
# ---------------------------------------------------------------------------


def _arc(p0: WaypointNode, nd: WaypointNode, step: float = 0.25) -> np.ndarray:
    cx, cy, r = float(nd.center_x_nm), float(nd.center_y_nm), float(nd.radius_nm)  # type: ignore[arg-type]
    a0 = math.atan2(p0.y_nm - cy, p0.x_nm - cx)
    a1 = math.atan2(nd.y_nm - cy, nd.x_nm - cx)
    sweep = (a1 - a0) % (2 * math.pi) if nd.turn_left else -((a0 - a1) % (2 * math.pi))
    n = max(2, int(abs(sweep) * r / step) + 1)
    ang = np.linspace(a0, a0 + sweep, n)
    return np.column_stack([cx + r * np.cos(ang), cy + r * np.sin(ang)])


def _polyline(nodes: Sequence[WaypointNode], step: float = 0.25) -> np.ndarray:
    pts = [np.array([[nodes[0].x_nm, nodes[0].y_nm]])]
    for p0, nd in zip(nodes, nodes[1:], strict=False):
        if nd.kind == "RF" and nd.center_x_nm is not None:
            seg = _arc(p0, nd, step)
        else:
            d = math.hypot(nd.x_nm - p0.x_nm, nd.y_nm - p0.y_nm)
            n = max(2, int(d / step) + 1)
            seg = np.column_stack(
                [np.linspace(p0.x_nm, nd.x_nm, n), np.linspace(p0.y_nm, nd.y_nm, n)]
            )
        pts.append(seg[1:])
    return np.vstack(pts)


class _FakeSim:
    """Kinematic stand-in for ``StrangetideSimulator`` (constant ground speed = lever CAS)."""

    def __init__(self) -> None:
        self.env = ENV
        self.calls: list[tuple[str, tuple[str, ...], float]] = []

    def _traj(self, f: ArrivalFlight, nodes, cas: float) -> Trajectory4D:  # type: ignore[no-untyped-def]
        xy = _polyline(list(nodes))
        ds = np.hypot(*np.diff(xy, axis=0).T)
        s = np.r_[0.0, np.cumsum(ds)]
        total = float(s[-1])
        cas_arr = np.where(s < total - 10.0, cas, cas + (190.0 - cas) * (1 - (total - s) / 10.0))
        cas_arr = np.minimum(cas_arr, cas)
        t = f.entry_time_s + np.r_[0.0, np.cumsum(ds * 3600.0 / np.maximum(cas_arr[1:], 1.0))]
        z = f.entry_alt_ft + (3_000.0 - f.entry_alt_ft) * s / total
        return Trajectory4D(
            flight_id=f.flight_id,
            t_s=t,
            xyz=np.column_stack([xy, z]),
            cas_kt=cas_arr,
            fuel_kg=total * (12.0 - cas / 100.0),
            faf_time_s=float(t[-1]),
            n_tokens=0,
        )

    def simulate_nodes_batch(self, specs):  # type: ignore[no-untyped-def]
        out = []
        for f, nodes, cas, _wind, _n, off in specs:
            self.calls.append((f.flight_id, tuple(n.ident for n in nodes), cas))
            tr = self._traj(f, nodes, cas)
            if off:
                tr = tr.__class__(**{**tr.__dict__, "off_chart": True})
            out.append(tr)
        return out

    def get_wave_nominals(self, wave):  # type: ignore[no-untyped-def]
        res = {}
        for f in wave.flights:
            nodes = [
                WaypointNode(f.entry_x_nm, f.entry_y_nm, kind="IF", ident="ENTRY"),
                _tf(-6.0, 0.0, "JOIN"),
                _tf(0.0, 0.0, "FAF"),
            ]
            tr = self._traj(f, nodes, 240.0)
            res[f.flight_id] = NominalFlightInfo(
                f.flight_id, tr, tr.faf_time_s, tr.faf_time_s - 40.0, tr.faf_time_s + 400.0
            )
        return res


def _hand_chart(wave: ArrivalWave) -> ProcedureChart:
    return build_hand_designed_merge_chart([wave], ENV)


def _two_flight_wave(t2: float = 600.0) -> ArrivalWave:
    return ArrivalWave(
        "w2",
        (
            _flight("a", -40.0, -30.0, 0.0, "NW"),
            _flight("b", 25.0, -40.0, t2, "SW"),
        ),
    )


def test_fake_sim_levers_pass_faf_gate_on_hand_chart() -> None:
    wave = _two_flight_wave()
    chart = _hand_chart(wave)
    sim = _FakeSim()
    for fl in wave.flights:
        lv = chart_levers_for_flight(fl, chart.branches_for(fl.entry_fix), _cfg())
        trajs = sim.simulate_nodes_batch([(fl, n, c.cas_kt, wave.wind, 0, False) for c, n in lv])
        assert all(check_faf_gate(t, ENV.faf_gate) == [] for t in trajs)


def test_solve_records_levers_and_realized_order() -> None:
    wave = _two_flight_wave()
    chart = _hand_chart(wave)
    sol = solve_wave_on_chart(wave, chart, ENV, _FakeSim(), config=_cfg())  # type: ignore[arg-type]
    assert sol.chart_only_feasible, sol.feasibility.reasons
    assert set(sol.assigned_levers) == {"a", "b"}
    for fid, lv in sol.assigned_levers.items():
        assert sol.assigned_branches[fid] == lv.branch_id
        assert lv.kind == "full" and lv.cas_kt in CHART_CAS_OPTIONS_KT
        assert lv.entry_offset_nm == pytest.approx(0.0)  # entries sit on the charted IF
    times = [sol.trajectories[f].faf_time_s for f in sol.sequence_order]
    assert times == sorted(times)
    assert sol.sequence_order == ("a", "b")
    assert all(not t.off_chart for t in sol.trajectories.values())


def test_solve_prefilters_levers_with_faf_gate() -> None:
    wave = _two_flight_wave()
    chart = _hand_chart(wave)

    class Bad(_FakeSim):
        def simulate_nodes_batch(self, specs):  # type: ignore[no-untyped-def]
            trs = super().simulate_nodes_batch(specs)
            # 280 kt levers arrive at the FAF too fast: CAS outside the gate window
            return [
                Trajectory4D(**{**t.__dict__, "cas_kt": np.full_like(t.cas_kt, 250.0)})
                if c == 280.0
                else t
                for t, (_f, _n, c, *_r) in zip(trs, specs, strict=True)
            ]

    sol = solve_wave_on_chart(wave, chart, ENV, Bad(), config=_cfg())  # type: ignore[arg-type]
    assert sol.chart_only_feasible
    assert all(lv.cas_kt != 280.0 for lv in sol.assigned_levers.values())


def test_beam_cost_includes_crossings(monkeypatch: pytest.MonkeyPatch) -> None:
    wave = _two_flight_wave()
    chart = _hand_chart(wave)
    calls: list[dict[str, object]] = []

    def fake_cross(tr, others, **kw):  # type: ignore[no-untyped-def]
        calls.append({"flight": tr.flight_id, "others": [o.flight_id for o in others], **kw})
        return 5 if tr.cas_kt[0] == 280.0 else 0

    monkeypatch.setattr(seq, "count_crossings_against", fake_cross)
    sol = solve_wave_on_chart(wave, chart, ENV, _FakeSim(), config=_cfg())  # type: ignore[arg-type]
    assert sol.chart_only_feasible
    assert calls
    assert all(c["exclude_final_nm"] == ENV.faf_gate.min_stabilized_nm + 0.5 for c in calls)
    assert all(c["vertical_thresh_ft"] == ENV.vertical_sep_ft for c in calls)
    assert all(c["others"] == ["a"] for c in calls if c["flight"] == "b")
    # the second flight avoids the (penalised) 280 kt lever the crossing-free ranking would take
    assert sol.assigned_levers["b"].cas_kt == 260.0
    assert sol.assigned_levers["a"].cas_kt == 280.0


def test_chart_failure_reports_far_entry() -> None:
    wave = ArrivalWave(
        "wf",
        (_flight("a", -40.0, -30.0, 0.0, "NW"), _flight("b", -30.0, -30.0, 600.0, "NW")),
    )
    chart = build_hand_designed_merge_chart(
        [ArrivalWave("ref", (_flight("r", -40.0, -30.0),))], ENV
    )
    sol = solve_wave_on_chart(wave, chart, ENV, _FakeSim(), config=_cfg())  # type: ignore[arg-type]
    assert not sol.chart_only_feasible and not sol.feasible_with_fallback
    assert sol.assigned_levers == {} and sol.n_off_chart_interventions == 0
    first = sol.feasibility.reasons[0]
    assert first.startswith("b:") and "10.0 NM" in first and "entry_capture_nm" in first
    assert any("missing 2 flights" in r for r in sol.feasibility.reasons)


def test_chart_failure_reports_beam_step(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(seq, "CHART_CAS_OPTIONS_KT", (240.0,))
    # one lever per flight and identical flights: the second cannot be separated
    wave = ArrivalWave(
        "wb", (_flight("a", -45.0, -25.0, 0.0), _flight("b", -45.0, -25.0, 0.0))
    )
    chart = ProcedureChart("one", (_rf_chart(),))
    cfg = _cfg(max_join_angle_deg=0.0)
    sol = solve_wave_on_chart(wave, chart, ENV, _FakeSim(), config=cfg)  # type: ignore[arg-type]
    assert not sol.chart_only_feasible
    assert sol.feasibility.reasons[0].startswith("beam emptied at step")
    assert sol.assigned_levers == {}


def test_fallback_is_reported_separately(monkeypatch: pytest.MonkeyPatch) -> None:
    wave = ArrivalWave(
        "wfb",
        (_flight("a", -40.0, -30.0, 0.0, "NW"), _flight("b", -30.0, -30.0, 600.0, "NW")),
    )
    chart = build_hand_designed_merge_chart(
        [ArrivalWave("ref", (_flight("r", -40.0, -30.0),))], ENV
    )
    sim = _FakeSim()
    direct = {
        f.flight_id: sim._traj(
            f,
            [
                WaypointNode(f.entry_x_nm, f.entry_y_nm, kind="IF", ident="E"),
                _tf(-6.0, 0.0, "JOIN"),
                _tf(0.0, 0.0, "FAF"),
            ],
            240.0,
        )
        for f in wave.flights
    }
    fb = SimpleNamespace(
        feasible=True,
        trajectories=direct,
        n_sim_calls=3,
        j_ops=1.0,
        drho=ENV.grid.zeros(),
        sequence_order=("a", "b"),
    )
    monkeypatch.setattr(seq, "solve_wave", lambda *a, **k: fb)
    sol = solve_wave_on_chart(
        wave, chart, ENV, sim, config=_cfg(allow_off_chart_fallback=True)  # type: ignore[arg-type]
    )
    assert sol.chart_only_feasible is False
    assert sol.n_off_chart_interventions == 2
    assert all(t.off_chart for t in sol.trajectories.values())
    assert sol.assigned_levers == {}
    assert set(sol.assigned_branches.values()) == {"OFF_CHART"}
    assert sol.feasibility.n_off_chart == 2


# ---------------------------------------------------------------------------
# Real simulator
# ---------------------------------------------------------------------------

DEMAND_DIR = Path(__file__).resolve().parents[1] / "data" / "adsb" / "KDFW" / "demand"


@pytest.mark.strangetide
def test_real_simulator_hand_chart_levers_pass_faf_gate() -> None:
    from mountaincarve.adsb.airports import KDFW
    from mountaincarve.adsb.waves import build_waves_from_adsb, load_all_demand
    from mountaincarve.inner.simulator import StrangetideSimulator

    if not DEMAND_DIR.is_dir() or not list(DEMAND_DIR.glob("*.parquet")):
        pytest.skip("KDFW ADS-B demand parquet files not present")
    env = make_kdfw_18r_env()
    waves = build_waves_from_adsb(
        load_all_demand(DEMAND_DIR), KDFW, "18R", env.frame, max_waves=30, max_flights=6
    )
    chart = build_hand_designed_merge_chart(waves, env)
    sim = StrangetideSimulator(env)
    wave = waves[0]
    checked = 0
    for fix in sorted({f.entry_fix for w in waves for f in w.flights}):
        brs = chart.branches_for(fix)
        # the flight that enters closest to the charted IF (a typical one for this stream)
        cands = [f for w in waves for f in w.flights if f.entry_fix == fix]
        fl = min(cands, key=lambda f: seq.entry_offset_nm(f, brs[0]))
        lv = chart_levers_for_flight(fl, brs, _cfg())
        assert lv, f"{fix}: no lever within the entry capture radius"
        trajs = sim.simulate_nodes_batch(
            [(fl, n, c.cas_kt, wave.wind, 0, False) for c, n in lv]
        )
        ok = [t for t in trajs if t.strangetide_feasible and t.reached_gate]
        passing = [t for t in ok if not check_faf_gate(t, env.faf_gate)]
        assert passing, f"{fix}: no lever passes the FAF gate"
        # every charted branch must be flyable, not just one per stream (NW_EXT regression)
        for br in brs:
            good = [
                t
                for (c, _), t in zip(lv, trajs, strict=True)
                if c.branch_id == br.branch_id
                and t.strangetide_feasible
                and t.reached_gate
                and not check_faf_gate(t, env.faf_gate)
            ]
            assert good, f"{br.branch_id}: no lever is flyable and passes the FAF gate"
        checked += 1
    assert checked >= 1
