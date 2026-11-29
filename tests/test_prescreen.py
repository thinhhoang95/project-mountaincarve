"""Stage 1 pre-screen: floor semantics, ETA estimate, and calibration (plan §3.3, §6 M0)."""

from __future__ import annotations

import math

import numpy as np
import pytest

from mountaincarve.adsb.waves import make_kdfw_18r_env
from mountaincarve.env import ArrivalFlight, Trajectory4D
from mountaincarve.inner.grammar import EditChain, StabilizedJoin, Vector
from mountaincarve.inner.prescreen import (
    FLOOR_MARGIN_S,
    estimate_faf_time_s,
    floor_from_scheduled,
    nominal_profile,
    prescreen_candidates,
)
from mountaincarve.inner.simulator import NominalFlightInfo, build_edit_geometry

ENV = make_kdfw_18r_env(cell_nm=2.0)
FLIGHT = ArrivalFlight("NW1", "NW", 0.0, -30.0, -22.0, 12_000.0, 260.0, "M")
GS_KT = 270.0


def _traj(fid: str, flight: ArrivalFlight, chain: EditChain) -> Trajectory4D:
    geom = build_edit_geometry(flight, chain, ENV.faf_gate)
    xy = geom.polyline_xy
    cum = np.r_[0.0, np.cumsum(np.hypot(*np.diff(xy, axis=0).T))]
    s = np.linspace(0.0, cum[-1], 200)
    pts = np.column_stack([np.interp(s, cum, xy[:, 0]), np.interp(s, cum, xy[:, 1])])
    t = flight.entry_time_s + s / GS_KT * 3600.0
    z = np.linspace(flight.entry_alt_ft, 3_200.0, len(s))
    return Trajectory4D(fid, t, np.column_stack([pts, z]), np.full(len(s), 250.0), 300.0,
                        float(t[-1]), 0)


def _nom_info() -> NominalFlightInfo:
    tr = _traj("NW1", FLIGHT, EditChain())
    return NominalFlightInfo("NW1", tr, tr.faf_time_s, tr.faf_time_s - 40.0, tr.faf_time_s + 450.0)


NOM = _nom_info()
VEC = EditChain(tokens=(Vector(30.0, 60.0, 8.0),))
LONG_JOIN = EditChain(join=StabilizedJoin(s_join_nm=12.0, intercept_deg=30.0))


def _est(chain: EditChain) -> float:
    geom = build_edit_geometry(FLIGHT, chain, ENV.faf_gate)
    return estimate_faf_time_s(FLIGHT, geom, NOM, 40.0)


def _screen(chains, slot, **kw):
    surv, rej = prescreen_candidates(FLIGHT, chains, NOM, slot, ENV, **kw)
    return {r.chain: r for r in surv + rej}


def test_nominal_estimate_matches_nominal_time() -> None:
    assert nominal_profile(NOM) is not None
    assert _est(EditChain()) == pytest.approx(NOM.t_nom_s, abs=5.0)
    assert _est(VEC) > _est(EditChain()) + 20.0  # a vector adds delay


def test_no_floor_never_rejects_early() -> None:
    slot = NOM.t_nom_s + 200.0  # every candidate arrives far before the slot
    out = _screen([EditChain(), VEC, LONG_JOIN], slot, eta_tol_s=25.0)
    assert all(r.passed for r in out.values())
    # arriving earlier than the slot is not penalized relative to arriving on it
    for r in out.values():  # no early-side penalty on the ranking score
        assert r.eta_err_s < 0.0
        assert r.score == pytest.approx(r.est_ops_cost + r.grid_cost)


def test_floor_rejects_only_truly_early() -> None:
    e_nom, e_vec = _est(EditChain()), _est(VEC)
    slot = e_vec + 10.0
    floor = e_nom + FLOOR_MARGIN_S + 5.0  # nominal is below the floor, vector is above
    out = _screen([EditChain(), VEC], slot, eta_tol_s=35.0, t_floor_s=floor)
    assert not out[EditChain()].passed and out[EditChain()].reject_reason.startswith("early")
    assert out[VEC].passed  # earlier than the slot but after the floor
    # within the margin of the floor is kept (estimate error allowance)
    out2 = _screen([EditChain()], slot, eta_tol_s=35.0, t_floor_s=e_nom + FLOOR_MARGIN_S - 2.0)
    assert out2[EditChain()].passed


def test_late_cut_applies_with_and_without_floor() -> None:
    e_vec = _est(VEC)
    slot = e_vec - 40.0
    for floor in (None, e_vec - 100.0):
        out = _screen([VEC], slot, eta_tol_s=25.0, t_floor_s=floor)
        assert not out[VEC].passed and out[VEC].reject_reason.startswith("late")


def test_deprecated_alias_maps_onto_floor() -> None:
    e_nom = _est(EditChain())
    slot = e_nom + 80.0
    ch = [EditChain(), VEC]
    old_true = _screen(ch, slot, eta_tol_s=100.0, allow_earlier_than_slot=True)
    none = _screen(ch, slot, eta_tol_s=100.0)
    assert {c: r.passed for c, r in old_true.items()} == {c: r.passed for c, r in none.items()}
    old_false = _screen(ch, slot, eta_tol_s=100.0, allow_earlier_than_slot=False)
    explicit = _screen(ch, slot, eta_tol_s=100.0, t_floor_s=slot)
    assert {c: r.passed for c, r in old_false.items()} == {c: r.passed for c, r in explicit.items()}
    assert not old_false[EditChain()].passed
    # an explicit floor wins over the alias
    win = _screen(ch, slot, eta_tol_s=100.0, t_floor_s=e_nom - 100.0, allow_earlier_than_slot=False)
    assert win[EditChain()].passed


def test_floor_from_scheduled_uses_leaders_at_or_before_slot() -> None:
    lead = _traj("L", FLIGHT, EditChain())
    late = _traj("X", FLIGHT, VEC)
    sep = ENV.time_sep("M", "M")
    f = floor_from_scheduled([(lead, "M"), (late, "M")], "M", lead.faf_time_s + 1.0, ENV)
    assert f == pytest.approx(lead.faf_time_s + sep)
    assert floor_from_scheduled([(late, "M")], "M", late.faf_time_s - 1.0, ENV) is None
    assert floor_from_scheduled([], "M", 1e9, ENV) is None


def test_invalid_geometry_is_rejected_with_reason() -> None:
    inside = ArrivalFlight("I", "NW", 0.0, -3.0, 1.0, 5_000.0, 220.0, "M")
    surv, rej = prescreen_candidates(inside, [EditChain()], NOM, 600.0, ENV)
    assert not surv or all(math.isfinite(r.est_faf_time_s) for r in surv)
    assert all(r.reject_reason for r in rej)


# --------------------------------------------------------------------------------------
# Real-simulator calibration (hand-built NW and SW flights)
# --------------------------------------------------------------------------------------

STREAM_FLIGHTS = {
    "NW": ArrivalFlight("cNW", "NW", 0.0, -30.0, -22.0, 12_000.0, 270.0, "M"),
    "SW": ArrivalFlight("cSW", "SW", 0.0, 5.0, -25.0, 15_000.0, 270.0, "M"),
}


@pytest.mark.strangetide
@pytest.mark.parametrize("stream", ["NW", "SW"])
def test_calibration_eta_error_and_no_total_miss(stream: str) -> None:
    from mountaincarve.env import ArrivalWave, WindSpec  # noqa: PLC0415
    from mountaincarve.inner.candidates import generate_candidates  # noqa: PLC0415
    from mountaincarve.inner.prescreen import calibrate_prescreen  # noqa: PLC0415
    from mountaincarve.inner.simulator import StrangetideSimulator  # noqa: PLC0415

    f = STREAM_FLIGHTS[stream]
    wind = WindSpec(from_deg=200.0, speed_kt=12.0)
    sim = StrangetideSimulator(ENV)
    wave = ArrivalWave("cal", (f,), wind, "nominal", {})
    info = sim.get_wave_nominals(wave)[f.flight_id]
    cands = generate_candidates(f, 45.0, n_candidates=30)
    cal = calibrate_prescreen(
        f, cands, info, info.t_nom_s + 45.0, [], wind, ENV, sim, eta_tol_s=35.0, top_k=6
    )
    assert cal.n_true_feasible > 0
    assert cal.mean_eta_abs_err_s < 10.0
    assert abs(cal.mean_eta_signed_err_s) < 6.0
    assert cal.n_feasible_in_prescreen > 0  # no total miss
    assert cal.best_feasible_survived is True
    assert cal.best_feasible_in_topk is True
    # remaining false rejections are only the intended late-side cut
    assert set(cal.false_rejections_by_reason) <= {"late"}
