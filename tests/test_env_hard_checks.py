"""Hard-check regressions for env.py (review findings C01-C03, G-C1, G-H4, G-H5)."""

from __future__ import annotations

import math

import numpy as np

from mountaincarve.env import (
    FAF_SPACING_TOL_S,
    ArrivalFlight,
    ArrivalWave,
    FafGate,
    KeepOutZone,
    TmaEnvironment,
    Trajectory4D,
    check_faf_gate,
    check_pair_separation,
    check_pair_separation_wake,
    check_trajectory_against_scheduled,
    check_wave_feasibility,
    count_coaltitude_crossings,
    count_crossings_against,
    stabilized_final_length_nm,
    wave_occupancy,
)
from mountaincarve.frame import FafFrame
from mountaincarve.grid import Grid3D


def _traj(
    fid: str,
    t: list[float] | np.ndarray,
    xyz: list[tuple[float, float, float]] | np.ndarray,
    *,
    faf_time_s: float | None = None,
    cas: float = 175.0,
) -> Trajectory4D:
    t_arr = np.asarray(t, dtype=float)
    return Trajectory4D(
        flight_id=fid,
        t_s=t_arr,
        xyz=np.asarray(xyz, dtype=float),
        cas_kt=np.full(len(t_arr), cas),
        fuel_kg=10.0,
        faf_time_s=float(t_arr[-1]) if faf_time_s is None else faf_time_s,
        n_tokens=0,
    )


def _env(**kw) -> TmaEnvironment:  # noqa: ANN003
    frame = FafFrame(faf_lat=32.9, faf_lon=-97.0, runway_heading_deg=180.0)
    grid = Grid3D(-40.0, -40.0, 2.0, 40, 40, (0.0, 5000.0, 10000.0, 20000.0))
    return TmaEnvironment(name="t", frame=frame, grid=grid, **kw)


# ---- FAF gate (C01) ---------------------------------------------------------------


def test_gate_codex_counterexample_fails() -> None:
    # 3.65 NM straight + a 45 deg kink at the end must not count as 4 NM stabilized
    tr = _traj("A", [0, 60, 62], [(-3.70, 0, 3000), (-0.05, 0, 3000), (0.0, 0.05, 3000)])
    gate = FafGate()
    assert stabilized_final_length_nm(tr, gate) == 0.0
    assert any("stabilized" in e for e in check_faf_gate(tr, gate))


def test_gate_heading_tolerance_enforced() -> None:
    # inside the 0.5 NM corridor everywhere, but a 30 deg zig-zag across the last 5 NM
    xs = np.linspace(-5.0, 0.0, 6)
    ys = np.array([0.0, 0.4, 0.0, 0.4, 0.0, 0.0])
    tr = _traj("A", np.arange(6) * 10.0, np.column_stack([xs, ys, np.full(6, 3000.0)]))
    assert stabilized_final_length_nm(tr, FafGate()) < 3.9  # headings 21.8 deg > 15 deg


def test_gate_interpolates_corridor_entry_and_tolerance() -> None:
    gate = FafGate()
    # long straight segment from (-4.5, -0.45)... entry inside corridor at coarse sampling
    # segment (-8, -1.0) -> (-3, 0.0): heading 11.3 deg, enters |y|<=0.5 at s=0.5 -> x=-5.5
    tr = _traj("A", [0, 50, 80], [(-8, -1.0, 3000), (-3, 0.0, 3000), (0, 0, 3000)])
    length = stabilized_final_length_nm(tr, gate)
    assert math.isclose(length, 5.5, abs_tol=1e-9)
    assert check_faf_gate(tr, gate) == []
    # 3.8 NM is outside 4.0 - 0.1
    short = _traj("A", [0, 60], [(-3.8, 0, 3000), (0, 0, 3000)])
    assert check_faf_gate(short, gate)
    ok_len = _traj("A", [0, 60], [(-3.95, 0, 3000), (0, 0, 3000)])
    assert check_faf_gate(ok_len, gate) == []


def test_gate_requires_monotone_progress() -> None:
    # backtracking in x inside the corridor
    tr = _traj(
        "A",
        [0, 20, 40, 60, 80],
        [(-6, 0, 3000), (-2, 0, 3000), (-3, 0, 3000), (-1, 0, 3000), (0, 0, 3000)],
    )
    assert stabilized_final_length_nm(tr, FafGate()) == 3.0  # only the -3 -> 0 tail


# ---- continuous separation (C02) ---------------------------------------------------


def test_pair_separation_between_samples_is_conflict() -> None:
    a = _traj("A", [0, 2], [(0, 0, 3000), (0, 0, 3000)])
    b = _traj("B", [0, 2], [(2.9999, -0.04, 3000), (2.9999, 0.04, 3000)])
    ok, dh, dv = check_pair_separation(a, b, 3.0, 1000.0)
    assert not ok
    assert math.isclose(dh, 2.9999, abs_tol=1e-9) and dv == 0.0


def test_pair_separation_single_instant_is_checked() -> None:
    a = _traj("A", [0, 10], [(0, 0, 3000), (5, 0, 3000)])
    b = _traj("B", [10, 20], [(5.5, 0, 3000), (9, 0, 3000)])
    ok, _, _ = check_pair_separation(a, b, 3.0, 1000.0)
    assert not ok  # touch at t=10, 0.5 NM apart
    c = _traj("C", [10, 20], [(15.0, 0, 3000), (19, 0, 3000)])
    assert check_pair_separation(a, c, 3.0, 1000.0)[0]


def test_pair_separation_vertical_window_only() -> None:
    # close horizontally the whole time, but vertical separation opens at t=5 s
    a = _traj("A", [0, 10], [(0, 0, 3000), (0, 0, 3000)])
    b = _traj("B", [0, 10], [(1, 0, 3000), (1, 0, 6000)])
    ok, dh, dv = check_pair_separation(a, b, 3.0, 1000.0)
    assert not ok and dh == 1.0 and dv < 1000.0
    # opens immediately: no conflict, pass returns min dv while horizontally violated
    b2 = _traj("B2", [0, 10], [(1, 0, 4000), (1, 0, 8000)])
    ok2, dh2, dv2 = check_pair_separation(a, b2, 3.0, 1000.0)
    assert ok2 and math.isinf(dh2) and math.isclose(dv2, 1000.0)


def test_pair_separation_pass_returns_infinities_when_disjoint() -> None:
    a = _traj("A", [0, 10], [(0, 0, 3000), (1, 0, 3000)])
    b = _traj("B", [20, 30], [(0, 0, 3000), (1, 0, 3000)])
    assert check_pair_separation(a, b, 3.0, 1000.0) == (True, math.inf, math.inf)


# ---- wake direction while overtaking (G-C1) ----------------------------------------


def _overtake_pair() -> tuple[Trajectory4D, Trajectory4D]:
    # Same altitude, parallel tracks 4.5 NM apart. B is faster and passes A in x at t=50 s
    # (closest approach 4.5 NM). A has 15 NM of path to go, B 30 NM, so by remaining path
    # A is ahead until t=75 s and B afterwards (separation is already > 6.7 NM by then).
    ta = _traj(
        "A", [0, 100, 150], [(-20, 4.5, 3000), (-10, 4.5, 3000), (-5, 4.5, 3000)], faf_time_s=500.0
    )
    tb = _traj("B", [0, 100], [(-30, 0, 3000), (0, 0, 3000)], faf_time_s=200.0)
    return ta, tb


def test_wake_direction_follows_physical_leader() -> None:
    env = _env()
    ta, tb = _overtake_pair()
    # A=L is physically ahead at closest approach: L->H minimum 3.0 applies -> legal.
    # The old FAF-order rule made B (H, first to the FAF) the leader: H->L 6.0 -> conflict.
    ok, _, _, _ = check_pair_separation_wake(ta, "L", tb, "H", env)
    assert ok
    # A=H ahead at closest approach: H->L 6.0 with 4.5 NM separation -> conflict
    ok2, dh, _, h_req = check_pair_separation_wake(ta, "H", tb, "L", env)
    assert not ok2 and h_req == 6.0 and dh < 6.0


def test_wake_pair_equals_plain_when_minima_equal() -> None:
    env = _env()
    ta, tb = _overtake_pair()
    ok_w, dh_w, dv_w, h = check_pair_separation_wake(ta, "M", tb, "M", env)
    ok_p, dh_p, dv_p = check_pair_separation(ta, tb, 3.0, env.vertical_sep_ft)
    assert h == 3.0 and (ok_w, dh_w, dv_w) == (ok_p, dh_p, dv_p)


# ---- FAF spacing report (G-H4.3) ---------------------------------------------------


def _final_traj(
    fid: str, t_end: float, y: float = 0.0, faf_time_s: float | None = None
) -> Trajectory4D:
    t = np.array([t_end - 100.0, t_end])
    return _traj(fid, t, [(-6.0, y, 3000.0), (0.0, y, 3000.0)], faf_time_s=faf_time_s)


def test_faf_spacing_has_no_hidden_slack_and_still_runs_4d() -> None:
    assert FAF_SPACING_TOL_S < 1e-3
    env = _env()
    wave = ArrivalWave(
        "w",
        (
            ArrivalFlight("A", "N", 0.0, -6, 0, 3000, 175, "M"),
            ArrivalFlight("B", "N", 0.0, -6, 0, 3000, 175, "M"),
        ),
    )
    # FAF spacing 84.5 s < 85 s (old code accepted this through its 1 s slack); the two
    # flown tracks also overlap in 4D (0.1 NM apart at the same altitude).
    trajs = {"A": _final_traj("A", 300.0), "B": _final_traj("B", 300.0, 0.1, faf_time_s=384.5)}
    rep = check_wave_feasibility(wave, trajs, env)
    assert not rep.feasible
    assert rep.faf_spacing_violations == (("A", "B", 84.5, 85.0),)
    # the spacing failure is not a fake (0, 0) 4D conflict, and the 4D check still ran
    assert len(rep.separation_conflicts) == 1
    assert rep.separation_conflicts[0][2] > 0.0
    # spacing exactly at the minimum is accepted
    ok = {"A": _final_traj("A", 300.0), "B": _final_traj("B", 300.0, 0.1, faf_time_s=385.0)}
    assert check_wave_feasibility(wave, ok, env).faf_spacing_violations == ()
    # a spacing-only failure still makes the wave infeasible
    far = {"A": _final_traj("A", 300.0), "B": _final_traj("B", 500.0, 0.0, faf_time_s=384.5)}
    rep_far = check_wave_feasibility(wave, far, env)
    assert not rep_far.feasible and not rep_far.separation_conflicts
    assert len(rep_far.faf_spacing_violations) == 1


def test_scheduled_check_reports_spacing_and_4d() -> None:
    env = _env()
    a = _final_traj("A", 300.0)
    b_close = _final_traj("B", 300.0, 0.1, faf_time_s=400.0)
    ok, reasons = check_trajectory_against_scheduled(b_close, "M", [(a, "M")], env)
    assert not ok and "4D sep conflict" in reasons[0]
    b_fast = _final_traj("B", 300.0, 0.1, faf_time_s=384.5)
    ok2, reasons2 = check_trajectory_against_scheduled(b_fast, "M", [(a, "M")], env)
    assert not ok2 and "FAF time sep" in reasons2[0]


# ---- keep-out exactness (C03) -------------------------------------------------------


def test_keepout_segment_through_polygon_between_samples() -> None:
    kz = KeepOutZone(
        "thin", ((-0.29, -0.1), (-0.21, -0.1), (-0.21, 0.1), (-0.29, 0.1)), 0.0, 10_000.0
    )
    seg = np.array([[-0.4, 0.0, 3000.0], [0.4, 0.0, 3000.0]])
    assert kz.violated_by(seg)
    miss = np.array([[-0.4, 0.5, 3000.0], [0.4, 0.5, 3000.0]])
    assert not kz.violated_by(miss)


def test_keepout_altitude_band_clipping_and_boundary() -> None:
    kz = KeepOutZone("box", ((0, 0), (1, 0), (1, 1), (0, 1)), 5000.0, 6000.0)
    # climbs through the band while over the box: samples both outside the band
    climb = np.array([[0.5, 0.5, 4000.0], [0.5, 0.5, 7000.0]])
    assert kz.violated_by(climb)
    # crosses the box laterally but only below the band
    below = np.array([[-1.0, 0.5, 4000.0], [2.0, 0.5, 4500.0]])
    assert not kz.violated_by(below)
    # reaches the band only after leaving the box laterally
    later = np.array([[0.5, 0.5, 3000.0], [3.0, 0.5, 8000.0]])
    assert not kz.violated_by(later)
    # boundary contact counts
    touch = np.array([[-1.0, 1.0, 5500.0], [2.0, 1.0, 5500.0]])
    assert kz.violated_by(touch)
    corner = np.array([[-1.0, -1.0, 5500.0], [1.0, 1.0, 5500.0]])
    assert kz.violated_by(corner)


# ---- phantom segments and crossings (G-H5) ------------------------------------------


def _xyz(points: list[tuple[float, float, float]]) -> np.ndarray:
    return np.asarray(points, dtype=float)


def test_wave_occupancy_does_not_join_nonadjacent_points() -> None:
    env = _env()
    # leaves the final box region (x >= -4.5, |y| <= 1) then comes back to it far to the
    # side: masking vertices would invent a segment between (-6, 0) and (-3, 5).
    pts = _xyz([(-10, 0, 3000), (-6, 0, 3000), (-4.0, 0.0, 3000), (-3, 5, 3000), (0, 5, 3000)])
    tr = _traj("A", np.arange(5) * 10.0, pts)
    occ = wave_occupancy({"A": tr}, env.grid, exclude_final_nm=4.5)
    total = float(occ.sum())
    # expected: (-10..-4.5 along y=0) = 5.5 NM; then the box exit leg from (-4,0) to
    # (-3,5): enters |y|>1 at y=1 (s=0.2): remaining length from there to (-3,5)
    leg = math.hypot(1.0, 5.0)
    expected = 5.5 + 0.8 * leg + 3.0
    assert math.isclose(total, expected, rel_tol=0.02)
    phantom = 5.5 + math.hypot(3.0, 5.0) + 3.0
    assert abs(total - phantom) > 0.5


def test_crossings_ignore_phantom_and_final_touch() -> None:
    # B's masked-vertex polyline would (wrongly) connect (-6, 0)->(-3, 5) through A's path
    a = _traj("A", np.arange(3) * 10.0, _xyz([(-5, 2.5, 3000), (-4.6, 2.5, 3000), (-2, 2.5, 3000)]))
    b = _traj(
        "B",
        np.arange(5) * 10.0,
        _xyz([(-10, 0, 3000), (-6, 0, 3000), (-4.0, 0.0, 3000), (-3, 5, 3000), (0, 5, 3000)]),
    )
    # A at y=2.5 spans x in [-5,-2]; B's real path crosses y=2.5 at x=-3.5 (inside the
    # x>-4.5 region, but |y|>1 so it is not excluded) -> true crossing of A's segment
    # (-4.6..-2). The phantom (-6,0)->(-3,5) would cross at x=-4.5 instead; both cross.
    assert count_coaltitude_crossings([a, b]) == 1
    # now shift A so only the phantom would cross: A spans x in [-5.5, -4.6] at y = 2.5
    a2 = _traj("A2", np.arange(2) * 10.0, _xyz([(-5.5, 2.5, 3000), (-4.6, 2.5, 3000)]))
    assert count_coaltitude_crossings([a2, b]) == 0


def test_shared_endpoint_at_join_is_not_a_crossing() -> None:
    # two arrivals merging onto the same box entry point at the same altitude
    a = _traj("A", np.arange(3) * 10.0, _xyz([(-12, 6, 3000), (-4.5, 1.0, 3000), (0, 0, 3000)]))
    b = _traj("B", np.arange(3) * 10.0, _xyz([(-12, -6, 3000), (-4.5, 1.0, 3000), (0, 0, 3000)]))
    assert count_coaltitude_crossings([a, b]) == 0


def test_downsample_keeps_last_vertex() -> None:
    # 60-point straight run: last-vertex crossing must not be dropped by pts[::step]
    n = 60
    xs = np.linspace(-30.0, -10.0, n)
    a = _traj("A", np.arange(n) * 1.0, np.column_stack([xs, np.zeros(n), np.full(n, 3000.0)]))
    # B's path crosses A's final leg exactly between the last two sampled vertices
    last_x = xs[-1]
    b = _traj(
        "B",
        np.arange(3) * 1.0,
        _xyz([(last_x - 0.05, y, 3000) for y in (3.0, -3.0, -9.0)]),
    )
    assert count_coaltitude_crossings([a, b]) == 1


def test_count_crossings_against_sequential_identity() -> None:
    rng = np.random.default_rng(7)
    trajs = []
    for k in range(7):
        x0, y0 = rng.uniform(-30, -15), rng.uniform(-20, 20)
        n = 12
        xs = np.linspace(x0, -4.0, n)
        ys = np.linspace(y0, 0.0, n) + rng.normal(0, 0.3, n)
        zs = np.linspace(rng.uniform(5000, 9000), 3000.0, n)
        trajs.append(_traj(f"F{k}", np.arange(n) * 20.0, np.column_stack([xs, ys, zs])))
    total = count_coaltitude_crossings(trajs)
    seq = sum(count_crossings_against(trajs[k], trajs[:k]) for k in range(len(trajs)))
    assert total == seq
    assert total > 0
