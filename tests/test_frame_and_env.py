"""Tests for FAF frame, keep-out zones, hard wave feasibility, and transition graph."""

from __future__ import annotations

import math

import numpy as np
import pytest

from mountaincarve.adsb.airports import KDFW
from mountaincarve.chart.extract import TransitionGraph
from mountaincarve.env import (
    ArrivalFlight,
    ArrivalWave,
    FafGate,
    KeepOutZone,
    TmaEnvironment,
    Trajectory4D,
    check_faf_gate,
    check_pair_separation,
    check_wave_feasibility,
    count_coaltitude_crossings,
)
from mountaincarve.frame import FafFrame
from mountaincarve.grid import Grid3D


def _dummy_traj(
    fid: str,
    x0: float,
    y0: float,
    t0: float,
    t1: float,
    z0: float = 8000.0,
    z1: float = 3000.0,
    cas1: float = 175.0,
    off_chart: bool = False,
) -> Trajectory4D:
    # Straight to (-5, 0) then stabilized final (-5, 0) -> (0, 0)
    t = np.linspace(t0, t1, 41)
    xs = np.concatenate([np.linspace(x0, -5.0, 31), np.linspace(-5.0, 0.0, 11)[1:]])
    ys = np.concatenate([np.linspace(y0, 0.0, 31), np.zeros(10)])
    zs = np.linspace(z0, z1, 41)
    cas = np.linspace(240.0, cas1, 41)
    return Trajectory4D(
        flight_id=fid,
        t_s=t,
        xyz=np.column_stack([xs, ys, zs]),
        cas_kt=cas,
        fuel_kg=100.0,
        faf_time_s=float(t[-1]),
        n_tokens=0,
        off_chart=off_chart,
    )


@pytest.mark.strangetide
def test_faf_frame_roundtrip_and_axes() -> None:
    frame = FafFrame.from_airport(KDFW, "18R", faf_dist_nm=5.0)
    rwy = KDFW.runway("18R")
    # Threshold should sit at (+5 NM, 0 NM) in FAF frame
    tx, ty = frame.to_faf(rwy.lat, rwy.lon)
    assert math.isclose(tx, 5.0, abs_tol=0.05)
    assert math.isclose(ty, 0.0, abs_tol=0.05)

    # Vectorized round-trip
    xs = np.array([-25.0, -4.0, 0.0, 18.5])
    ys = np.array([-30.0, 0.0, 0.0, -12.0])
    lats, lons = frame.to_latlon_many(xs, ys)
    xs2, ys2 = frame.to_faf_many(lats, lons)
    assert np.allclose(xs, xs2, atol=1e-4)
    assert np.allclose(ys, ys2, atol=1e-4)


def test_keep_out_zone_horizontal_and_vertical() -> None:
    kz = KeepOutZone(
        name="box",
        polygon_nm=((0.0, 0.0), (10.0, 0.0), (10.0, 10.0), (0.0, 10.0)),
        z_min_ft=1000.0,
        z_max_ft=5000.0,
    )
    inside = np.array([[5.0, 5.0, 3000.0]])
    above = np.array([[5.0, 5.0, 7000.0]])
    outside = np.array([[-2.0, 5.0, 3000.0]])
    assert kz.violated_by(inside)
    assert not kz.violated_by(above)
    assert not kz.violated_by(outside)


def test_faf_gate_and_pair_separation() -> None:
    gate = FafGate()
    t1 = _dummy_traj("A", -25.0, -15.0, 0.0, 400.0)
    t2 = _dummy_traj("B", -25.0, -15.0, 120.0, 520.0)
    t_close = _dummy_traj("C", -25.0, -15.0, 10.0, 410.0)
    assert check_faf_gate(t1, gate) == []
    ok, _, _ = check_pair_separation(t1, t2, min_horiz_nm=3.0, min_vert_ft=1000.0)
    assert ok
    ok_close, dh, dv = check_pair_separation(t1, t_close, min_horiz_nm=3.0, min_vert_ft=1000.0)
    assert not ok_close
    assert dh < 3.0 and dv < 1000.0


@pytest.mark.strangetide
def test_hard_wave_feasibility_and_off_chart_gate() -> None:
    frame = FafFrame.from_airport(KDFW, "18R")
    grid = Grid3D(-40.0, -40.0, 2.0, 40, 40, (0.0, 5000.0, 10000.0, 20000.0))
    env = TmaEnvironment(name="test", frame=frame, grid=grid)
    wave = ArrivalWave(
        wave_id="w0",
        flights=(
            ArrivalFlight("A", "NW", 0.0, -25.0, -15.0, 8000.0, 240.0, "M"),
            ArrivalFlight("B", "NW", 120.0, -25.0, -15.0, 8000.0, 240.0, "M"),
        ),
    )
    trajs = {
        "A": _dummy_traj("A", -25.0, -15.0, 0.0, 400.0),
        "B": _dummy_traj("B", -25.0, -15.0, 120.0, 520.0, off_chart=True),
    }
    rep_free = check_wave_feasibility(wave, trajs, env, require_on_chart=False)
    assert rep_free.feasible
    assert rep_free.n_off_chart == 1

    rep_chart = check_wave_feasibility(wave, trajs, env, require_on_chart=True)
    assert not rep_chart.feasible
    assert rep_chart.n_off_chart == 1


def test_coaltitude_crossings() -> None:
    # Two perpendicular tracks crossing at (-15, -15) at the same altitude vs 2000 ft apart
    t_a = Trajectory4D(
        "A",
        np.linspace(0, 100, 11),
        np.column_stack([np.linspace(-25, -5, 11), np.full(11, -15.0), np.full(11, 8000.0)]),
        np.full(11, 220.0),
        50.0,
        100.0,
        0,
    )
    t_b_same = Trajectory4D(
        "B",
        np.linspace(0, 100, 11),
        np.column_stack([np.full(11, -15.0), np.linspace(-25, -5, 11), np.full(11, 8200.0)]),
        np.full(11, 220.0),
        50.0,
        100.0,
        0,
    )
    t_b_sep = Trajectory4D(
        "B2",
        np.linspace(0, 100, 11),
        np.column_stack([np.full(11, -15.0), np.linspace(-25, -5, 11), np.full(11, 10500.0)]),
        np.full(11, 220.0),
        50.0,
        100.0,
        0,
    )
    assert count_coaltitude_crossings([t_a, t_b_same]) == 1
    assert count_coaltitude_crossings([t_a, t_b_sep]) == 0


def test_transition_graph_preserves_crossing_without_invented_junction() -> None:
    grid = Grid3D(-10.0, -10.0, 2.0, 10, 10, (0.0, 5000.0, 10000.0))
    tg = TransitionGraph()
    # Flow 1 goes west->east through cell (1, 5, 5)
    west_east = np.column_stack([np.linspace(-5.0, 5.0, 21), np.full(21, 1.0), np.full(21, 7000.0)])
    # Flow 2 goes south->north through the exact same cell (1, 5, 5)
    south_north = np.column_stack([np.full(21, 1.0), np.linspace(-5.0, 5.0, 21), np.full(21, 7000.0)])
    tg.add_trajectory(west_east, grid)
    tg.add_trajectory(south_north, grid)

    # Straight-through turns exist, but cross-flow turn (west -> center -> north) must NOT exist
    assert tg.allows_turn((1, 5, 4), (1, 5, 5), (1, 5, 6))
    assert tg.allows_turn((1, 4, 5), (1, 5, 5), (1, 6, 5))
    assert not tg.allows_turn((1, 5, 4), (1, 5, 5), (1, 6, 5))
