"""Metrics: paired scoring guards and separate reporting of fallback waves."""

from __future__ import annotations

import math
from types import SimpleNamespace

import numpy as np
import pytest

from mountaincarve.env import ArrivalFlight, ArrivalWave, FafGate, Trajectory4D
from mountaincarve.grid import Grid3D
from mountaincarve.metrics import build_policy_eval, summarize_policy

GRID = Grid3D(-40.0, -40.0, 2.0, 40, 40, (0.0, 5000.0, 10000.0, 20000.0))
ENV = SimpleNamespace(grid=GRID, faf_gate=FafGate())


class StubSim:
    def get_wave_nominals(self, wave: ArrivalWave) -> dict[str, SimpleNamespace]:
        return {f.flight_id: SimpleNamespace(t_nom_s=300.0) for f in wave.flights}


def _wave(wid: str, n: int = 2) -> ArrivalWave:
    fl = tuple(
        ArrivalFlight(f"{wid}{i}", "NW", 60.0 * i, -25.0, -15.0, 8000.0, 240.0, "M")
        for i in range(n)
    )
    return ArrivalWave(wave_id=wid, flights=fl)


def _traj(fid: str, faf_t: float = 400.0, fuel: float = 100.0) -> Trajectory4D:
    xs = np.linspace(-25.0, 0.0, 26)
    return Trajectory4D(
        flight_id=fid,
        t_s=np.linspace(0.0, faf_t, 26),
        xyz=np.column_stack([xs, np.linspace(-15.0, 0.0, 26), np.full(26, 5000.0)]),
        cas_kt=np.full(26, 220.0),
        fuel_kg=fuel,
        faf_time_s=faf_t,
        n_tokens=0,
    )


def _eval(wid: str, complete: bool = True, fallback: bool = False, off: int = 0, n: int = 2):
    wave = _wave(wid, n)
    trajs = {f.flight_id: _traj(f.flight_id) for f in wave.flights}
    return build_policy_eval(
        wave, trajs, StubSim(), complete_primary=complete,
        feasible_with_fallback=fallback, n_off_chart=off, j_ops=1.5,
    )


def test_complete_with_missing_trajectory_raises() -> None:
    wave = _wave("w", 2)
    trajs = {wave.flights[0].flight_id: _traj(wave.flights[0].flight_id)}
    with pytest.raises(ValueError, match="no trajectory"):
        build_policy_eval(
            wave, trajs, StubSim(), complete_primary=True,
            feasible_with_fallback=False, n_off_chart=0, j_ops=1.0,
        )


def test_incomplete_wave_has_nan_j_ops_fuel_delay() -> None:
    e = _eval("w", complete=False, fallback=True, off=1)
    assert math.isnan(e.j_ops) and math.isnan(e.fuel_kg) and math.isnan(e.mean_delay_s)
    assert e.delays_s == ()


def test_complete_wave_scores() -> None:
    e = _eval("w")
    assert e.j_ops == 1.5 and e.fuel_kg == 200.0
    assert e.delays_s == (100.0, 100.0)


def test_paired_ids_missing_or_incomplete_raise() -> None:
    evals = [_eval("a"), _eval("b", complete=False)]
    with pytest.raises(ValueError, match=r"\['b', 'c'\]"):
        summarize_policy("p", evals, ENV, paired_wave_ids={"a", "b", "c"})
    s = summarize_policy("p", evals, ENV, paired_wave_ids={"a"})
    assert s.n_scored == 1 and s.n_complete == 1


def test_fallback_wave_reported_separately_from_fuel_and_delay() -> None:
    base = summarize_policy("p", [_eval("a")], ENV)
    mixed = summarize_policy(
        "p", [_eval("a"), _eval("f", complete=False, fallback=True, off=3)], ENV
    )
    assert mixed.n_fallback_waves == 1 and mixed.n_off_chart_flights == 3
    assert mixed.n_incomplete == 1 and mixed.n_scored == 1
    for name in (
        "mean_fuel_kg", "mean_fuel_per_flight_kg", "mean_delay_s",
        "p90_delay_s", "p95_delay_s", "max_delay_s",
    ):
        assert getattr(mixed, name) == getattr(base, name)


def test_fuel_per_flight_vs_per_wave() -> None:
    s = summarize_policy("p", [_eval("a", n=2), _eval("b", n=4)], ENV)
    assert s.mean_fuel_kg == pytest.approx(300.0)  # mean total per wave
    assert s.mean_fuel_per_flight_kg == pytest.approx(100.0)
    assert s.mean_delay_s == pytest.approx(100.0)


def test_no_upstream_footprint_is_nan_not_zero() -> None:
    # Whole track lies inside the stabilized-final exclusion, so no upstream footprint.
    wave = _wave("w", 1)
    xs = np.linspace(-1.0, 0.0, 11)
    tr = Trajectory4D(
        flight_id=wave.flights[0].flight_id,
        t_s=np.linspace(0.0, 400.0, 11),
        xyz=np.column_stack([xs, np.zeros(11), np.full(11, 3000.0)]),
        cas_kt=np.full(11, 180.0),
        fuel_kg=50.0,
        faf_time_s=400.0,
        n_tokens=0,
    )
    e = build_policy_eval(
        wave, {tr.flight_id: tr}, StubSim(), complete_primary=True,
        feasible_with_fallback=False, n_off_chart=0, j_ops=1.0,
    )
    s = summarize_policy("p", [e], ENV)
    assert s.n_scored == 1
    assert math.isnan(s.upstream_concentration_hhi) and math.isnan(s.upstream_effective_cells)
    none = summarize_policy("p", [_eval("x", complete=False)], ENV)
    assert math.isnan(none.upstream_effective_cells) and none.n_scored == 0
