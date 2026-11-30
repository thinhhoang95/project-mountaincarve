"""Strangetide adapter: entry heading, output sampling, token semantics, JOIN lead margin."""

from __future__ import annotations

import math

import numpy as np
import pytest

from mountaincarve.adsb.waves import make_kdfw_18r_env
from mountaincarve.env import ArrivalFlight, Trajectory4D, WindSpec
from mountaincarve.inner.grammar import Arc, Dogleg, EditChain, Speed, StabilizedJoin, Vector
from mountaincarve.inner.simulator import (
    EditGeometry,
    StrangetideSimulator,
    WaypointNode,
    build_edit_geometry,
)

ENV = make_kdfw_18r_env()
NO_WIND = WindSpec(from_deg=0.0, speed_kt=0.0, upper_from_deg=0.0, upper_speed_kt=0.0)
CROSSWIND = WindSpec(from_deg=90.0, speed_kt=25.0, upper_from_deg=90.0, upper_speed_kt=35.0)


def _flight(fid: str, x: float, y: float, cas: float = 260.0) -> ArrivalFlight:
    return ArrivalFlight(fid, "E", 0.0, x, y, 11_000.0, cas)


NW = _flight("NW", -30.0, 22.0)
SW = _flight("SW", 5.0, -25.0)


def stabilized_length_nm(traj: Trajectory4D, tol_y: float = 0.5, tol_deg: float = 15.0) -> float:
    """Length of the continuous flown segment ending at the FAF: |y| <= tol_y, track within
    tol_deg of +x, strictly increasing x."""
    x, y = traj.xyz[:, 0], traj.xyz[:, 1]
    i = len(x) - 1
    if i < 1 or abs(y[i]) > tol_y:
        return 0.0
    start = i
    while i > 0:
        dx, dy = x[i] - x[i - 1], y[i] - y[i - 1]
        if dx <= 0.0 or abs(y[i - 1]) > tol_y or abs(math.degrees(math.atan2(dy, dx))) > tol_deg:
            break
        i -= 1
        start = i
    return float(x[-1] - x[start])


# --- H08: policy-independent entry heading ---------------------------------------------------


@pytest.mark.strangetide
def test_entry_heading_independent_of_candidate_route() -> None:
    sim = StrangetideSimulator(ENV)
    chains = [
        EditChain(),
        EditChain(tokens=(Vector(30.0, -60.0, 8.0),)),
        EditChain(tokens=(Vector(60.0, 45.0, 12.0),), join=StabilizedJoin(8.0, 20.0)),
    ]
    headings = []
    for ch in chains:
        geom = build_edit_geometry(NW, ch, ENV.faf_gate)
        job = sim._build_job(NW, geom.nodes, geom.target_cas_kt, NO_WIND)
        assert job is not None
        headings.append(job[0].initial.heading_deg)
    # chart-style route passed straight to simulate_nodes_batch
    chart = [
        WaypointNode(-30.0, 22.0, kind="IF", ident="ENTRY"),
        WaypointNode(-25.0, -10.0, ident="C1"),
        WaypointNode(-10.0, 0.0, ident="C2"),
        WaypointNode(0.0, 0.0, ident="FAF"),
    ]
    job = sim._build_job(NW, chart, 240.0, NO_WIND)
    assert job is not None
    headings.append(job[0].initial.heading_deg)
    assert max(headings) - min(headings) < 1e-9


@pytest.mark.strangetide
def test_first_sample_state_identical_for_two_chains() -> None:
    sim = StrangetideSimulator(ENV)
    a, b = sim.simulate_chains_batch(
        NW, [EditChain(), EditChain(tokens=(Vector(30.0, -60.0, 8.0),))], NO_WIND
    )
    np.testing.assert_allclose(a.xyz[0], b.xyz[0])
    # second sample is 2 s later on the same initial heading: nearly the same position
    assert np.hypot(*(a.xyz[1, :2] - b.xyz[1, :2])) < 0.02


# --- C02: output sampling ----------------------------------------------------------------------


@pytest.mark.strangetide
def test_default_output_sampling_is_fine_and_configurable() -> None:
    fine = StrangetideSimulator(ENV).simulate_chains_batch(NW, [EditChain()], NO_WIND)[0]
    coarse = StrangetideSimulator(ENV, output_dt_s=10.0).simulate_chains_batch(
        NW, [EditChain()], NO_WIND
    )[0]
    assert np.median(np.diff(fine.t_s)) <= 2.5
    assert np.median(np.diff(coarse.t_s)) >= 9.0
    assert len(fine.t_s) > 3 * len(coarse.t_s)
    with pytest.raises(ValueError):
        StrangetideSimulator(ENV, output_dt_s=0.0)


# --- H07: token semantics ----------------------------------------------------------------------


def test_speed_with_late_start_is_invalid() -> None:
    geom = build_edit_geometry(NW, EditChain(tokens=(Speed(120.0, 220.0),)), ENV.faf_gate)
    assert not geom.valid
    assert "Speed" in geom.invalid_reason
    ok = build_edit_geometry(NW, EditChain(tokens=(Speed(0.0, 220.0),)), ENV.faf_gate)
    assert ok.valid and ok.target_cas_kt == 220.0 and ok.token_start_s == (0.0,)


@pytest.mark.strangetide
def test_late_speed_chain_rejected_by_simulator_and_constant_cas_orders_faf_time() -> None:
    sim = StrangetideSimulator(ENV)
    late, t0, t_slow, t_nom = sim.simulate_chains_batch(
        NW,
        [
            EditChain(tokens=(Speed(120.0, 220.0),)),
            EditChain(tokens=(Speed(0.0, 220.0),)),
            EditChain(tokens=(Speed(0.0, 190.0),)),
            EditChain(),
        ],
        NO_WIND,
    )
    assert not late.reached_gate and math.isinf(late.faf_time_s)
    assert t_nom.reached_gate and t0.reached_gate and t_slow.reached_gate
    assert t0.faf_time_s > t_nom.faf_time_s + 20.0
    assert t_slow.faf_time_s > t0.faf_time_s + 20.0


def test_lateral_tokens_use_one_clock_and_reschedule_explicitly() -> None:
    ch = EditChain(tokens=(Vector(20.0, 30.0, 6.0), Vector(25.0, -30.0, 4.0)))
    geom = build_edit_geometry(NW, ch, ENV.faf_gate)
    assert geom.valid and len(geom.token_start_s) == 2
    first, second = geom.token_start_s
    assert first == pytest.approx(20.0)
    # 6 NM leg at ~0.07 NM/s completes long after t=25: the second token waits for it
    assert second > 25.0 + 30.0
    assert second == pytest.approx(first + 6.0 / (260.0 * 1.12 / 3600.0), rel=1e-6)
    # a Speed token contributes a 0.0 entry and does not disturb the clock
    g2 = build_edit_geometry(NW, EditChain(tokens=(Speed(0.0, 260.0), ch.tokens[0])), ENV.faf_gate)
    assert g2.token_start_s == (0.0, pytest.approx(20.0))


def test_token_beyond_reference_leg_is_invalid_not_silently_shifted() -> None:
    near = _flight("NEAR", -12.0, 3.0)
    geom = build_edit_geometry(near, EditChain(tokens=(Vector(200.0, 30.0, 5.0),)), ENV.faf_gate)
    assert not geom.valid and "t_start" in geom.invalid_reason


def test_arc_start_recorded_and_geometry_type() -> None:
    ch = EditChain(tokens=(Arc(40.0, 4.0, 90.0),))
    geom = build_edit_geometry(NW, ch, ENV.faf_gate)
    assert isinstance(geom, EditGeometry)
    assert geom.valid and geom.token_start_s == (pytest.approx(40.0),)


def test_tactical_vector_starts_on_structural_route_and_keeps_next_offset() -> None:
    from mountaincarve.inner.simulator import min_turn_radius_nm

    offsets = (Dogleg(0.7, 9.0),)
    shaped = build_edit_geometry(NW, EditChain(structural=offsets), ENV.faf_gate)
    tactical = Vector(100.0, 20.0, 4.0)
    mixed = build_edit_geometry(NW, EditChain((tactical,), structural=offsets), ENV.faf_gate)
    assert shaped.valid and mixed.valid
    xy = shaped.polyline_xy
    s = np.r_[0.0, np.cumsum(np.linalg.norm(np.diff(xy, axis=0), axis=1))]
    station = 100.0 * NW.entry_cas_kt * 1.12 / 3600
    i = next(i for i, n in enumerate(mixed.nodes) if n.ident == "VEC0")
    start, end = mixed.nodes[i-1:i+1]
    expected = [np.interp(station, s, xy[:, j]) for j in (0, 1)]
    np.testing.assert_allclose([start.x_nm, start.y_nm], expected, atol=0.01)
    assert math.dist((start.x_nm, start.y_nm), (end.x_nm, end.y_nm)) == pytest.approx(4)
    assert any(n.ident == "D0" for n in mixed.nodes[i+1:])
    for n in mixed.nodes:
        if n.kind == "RF":
            assert n.radius_nm >= min_turn_radius_nm(NW.entry_cas_kt, NW.entry_alt_ft)


# --- C01 support: JOIN lead margin ------------------------------------------------------------


@pytest.mark.parametrize("ang", [20, 30])
def test_join_is_tangent_and_ends_at_requested_final(ang: int) -> None:
    geom = build_edit_geometry(NW, EditChain(join=StabilizedJoin(4.0, ang)), ENV.faf_gate)
    join = geom.nodes[-2]
    assert join.ident == "JOIN" and join.kind == "RF"
    assert (join.x_nm, join.y_nm) == pytest.approx((-4.0, 0.0))
    assert join.center_x_nm == pytest.approx(join.x_nm)
    assert join.center_y_nm == pytest.approx(join.radius_nm if join.turn_left else -join.radius_nm)


@pytest.mark.strangetide
@pytest.mark.parametrize("wind", [NO_WIND, CROSSWIND], ids=["calm", "crosswind"])
def test_flown_stabilized_length_meets_s_join(wind: WindSpec) -> None:
    sim = StrangetideSimulator(ENV)
    for flight in (NW, SW):
        side = 1.0 if flight.entry_y_nm > 0 else -1.0
        for ang in (20, 30):
            join = StabilizedJoin(4.0, ang)
            chains = [
                EditChain(join=join),
                EditChain(tokens=(Vector(30.0, -side * 30.0, 6.0),), join=join),
            ]
            for ch, tr in zip(chains, sim.simulate_chains_batch(flight, chains, wind), strict=True):
                assert tr.reached_gate, (flight.flight_id, ang, ch)
                length = stabilized_length_nm(tr)
                assert length >= 4.0, (flight.flight_id, ang, ch.n_tokens, wind, length)
