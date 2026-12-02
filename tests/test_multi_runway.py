"""Tests for multi-runway TMA environments, independent parallel finals, and 4-entry scaling."""

from __future__ import annotations

import math

import numpy as np
import pytest

from mountaincarve.adsb.waves import ALL_CORNER_STREAMS, make_kdfw_env
from mountaincarve.chart.extract import ChartBranch, ProcedureChart, extract_chart
from mountaincarve.chart.sequencer import (
    ChartSequencerConfig,
    build_hand_designed_merge_chart,
    solve_wave_on_chart,
)
from mountaincarve.chart.validate import validate_branch, validate_chart
from mountaincarve.env import (
    FAA_INDEPENDENT_PARALLEL_SEP_NM,
    ArrivalFlight,
    ArrivalWave,
    FafGate,
    RunwaySpec,
    Trajectory4D,
    WindSpec,
    check_faf_gate,
    check_pair_separation_wake,
    check_wave_feasibility,
)
from mountaincarve.inner.grammar import EditChain
from mountaincarve.inner.sequencer import SequencerConfig, solve_wave
from mountaincarve.inner.simulator import (
    StrangetideSimulator,
    build_edit_geometry,
    tangent_final,
)
from mountaincarve.outer.phase1 import run_phase1
from mountaincarve.outer.schedule import Phase1Config


def _straight_final_traj(
    fid: str,
    rwy: RunwaySpec,
    *,
    t0: float = 0.0,
    s_start_nm: float = 10.0,
    z_start_ft: float = 4_000.0,
    z_end_ft: float = 3_000.0,
    cas_kt: float = 180.0,
    turn_on_offset_y_nm: float = 0.0,
    turn_on_x_nm: float = -6.0,
) -> Trajectory4D:
    """Synthetic piecewise-linear trajectory in ``rwy`` local frame mapped to global TMA."""
    if abs(turn_on_offset_y_nm) > 1e-6:
        # Turn-on segment from (-s_start_nm, turn_on_offset_y_nm) to (turn_on_x_nm, 0),
        # then stabilized straight final to (0, 0).
        lpts = np.array(
            [
                [-s_start_nm, turn_on_offset_y_nm],
                [turn_on_x_nm, 0.0],
                [0.0, 0.0],
            ],
            dtype=float,
        )
        segs = np.hypot(np.diff(lpts[:, 0]), np.diff(lpts[:, 1]))
        # Dense samples along both legs
        pts_list = []
        for idx in range(len(lpts) - 1):
            n = max(10, int(math.ceil(segs[idx] / 0.25)))
            f = np.linspace(0.0, 1.0, n, endpoint=(idx == len(lpts) - 2))
            pts_list.append(lpts[idx] + f[:, None] * (lpts[idx + 1] - lpts[idx]))
        lxy = np.vstack(pts_list)
    else:
        xs = np.linspace(-s_start_nm, 0.0, 41)
        lxy = np.column_stack([xs, np.zeros_like(xs)])

    seg_len = np.hypot(np.diff(lxy[:, 0]), np.diff(lxy[:, 1]))
    cum = np.r_[0.0, np.cumsum(seg_len)]
    total = float(cum[-1])
    speed_nm_s = cas_kt / 3600.0
    t_s = t0 + cum / speed_nm_s
    z_ft = z_start_ft + (cum / max(total, 1e-6)) * (z_end_ft - z_start_ft)
    gxy = rwy.to_global_xy(lxy)
    return Trajectory4D(
        flight_id=fid,
        t_s=t_s,
        xyz=np.column_stack([gxy, z_ft]),
        cas_kt=np.full(len(t_s), cas_kt, dtype=float),
        fuel_kg=100.0,
        faf_time_s=float(t_s[-1]),
        n_tokens=0,
        runway=rwy.ident,
    )


def test_runway_spec_roundtrip_transforms() -> None:
    for rwy in (
        RunwaySpec("17C", faf_x_nm=0.0, faf_y_nm=1.45, course_rad=0.0),
        RunwaySpec("13R", faf_x_nm=1.61, faf_y_nm=-4.72, course_rad=math.radians(41.0)),
        RunwaySpec("36L", faf_x_nm=12.21, faf_y_nm=0.0, course_rad=math.pi),
    ):
        gx, gy = rwy.to_global(-5.0, 2.5)
        lx, ly = rwy.to_local(gx, gy)
        assert lx == pytest.approx(-5.0, abs=1e-9)
        assert ly == pytest.approx(2.5, abs=1e-9)
        arr = np.array([[-8.0, -1.5], [0.0, 0.0]], dtype=float)
        rt = rwy.to_local_xy(rwy.to_global_xy(arr))
        np.testing.assert_allclose(rt, arr, atol=1e-9)


def test_kdfw_independent_parallel_qualification() -> None:
    env_dual = make_kdfw_env(("18R", "17C"))
    assert env_dual.is_multi_runway
    assert env_dual.independent_parallel_sep_nm == pytest.approx(FAA_INDEPENDENT_PARALLEL_SEP_NM)
    assert env_dual.are_independent_parallels("18R", "17C")
    assert not env_dual.are_independent_parallels("18R", "18R")

    env_disabled = make_kdfw_env(("18R", "17C"), independent_parallel_sep_nm=None)
    assert not env_disabled.are_independent_parallels("18R", "17C")

    env_quad = make_kdfw_env(("18R", "17C", "17L", "13R"))
    assert env_quad.are_independent_parallels("18R", "17C")
    assert env_quad.are_independent_parallels("17C", "17L")
    assert env_quad.are_independent_parallels("18R", "17L")
    # Diagonal 13R is angled ~41 deg from 18R -> never qualifies as independent parallel
    assert not env_quad.are_independent_parallels("18R", "13R")

    # Closely spaced parallels 18R/18L (0.20 NM < 0.71 NM) do not qualify
    env_close = make_kdfw_env(("18R", "18L"))
    assert not env_close.are_independent_parallels("18R", "18L")

    # Opposite direction (North flow) 36L/35C qualify identically
    env_north = make_kdfw_env(("36L", "35C"))
    assert env_north.are_independent_parallels("36L", "35C")


def test_independent_parallel_final_waiver_and_turn_on_enforcement() -> None:
    env = make_kdfw_env(("18R", "17C"))
    env_strict = make_kdfw_env(("18R", "17C"), independent_parallel_sep_nm=None)
    r18 = env.runway_spec("18R")
    r17 = env.runway_spec("17C")

    # 1. Both aircraft fully established on their own parallel finals at identical altitude & time
    # (1.45 NM lateral sep < 3 NM). Allowed under KDFW independent parallel rule; rejected if disabled.
    tr_18 = _straight_final_traj("A18", r18, t0=0.0, z_start_ft=3_500.0, z_end_ft=3_000.0)
    tr_17 = _straight_final_traj("B17", r17, t0=0.0, z_start_ft=3_500.0, z_end_ft=3_000.0)
    assert not check_faf_gate(tr_18, r18.faf_gate, runway=r18)
    assert not check_faf_gate(tr_17, r17.faf_gate, runway=r17)

    ok_indep, _, _, _ = check_pair_separation_wake(tr_18, "M", tr_17, "M", env)
    assert ok_indep
    ok_strict, dh, _, _ = check_pair_separation_wake(tr_18, "M", tr_17, "M", env_strict)
    assert not ok_strict
    assert dh == pytest.approx(1.45, abs=0.05)

    # Full wave feasibility: simultaneous FAF times on DIFFERENT runways pass (no cross-runway wake sep)
    f18 = ArrivalFlight("A18", "NW", 0.0, -10.0, 0.0, 3_500.0, 180.0, "M", runway="18R")
    f17 = ArrivalFlight("B17", "NE", 0.0, -10.0, 1.45, 3_500.0, 180.0, "M", runway="17C")
    wave = ArrivalWave("W_PAR", (f18, f17))
    rep = check_wave_feasibility(wave, {"A18": tr_18, "B17": tr_17}, env)
    assert rep.feasible, rep.reasons

    # 2. Same runway (18R + 18R) simultaneous arrival MUST fail FAF wake time spacing
    tr_18b = _straight_final_traj("A18B", r18, t0=20.0, z_start_ft=5_000.0, z_end_ft=3_000.0)
    f18b = ArrivalFlight("A18B", "SW", 20.0, -10.0, 0.0, 5_000.0, 180.0, "M", runway="18R")
    rep_same = check_wave_feasibility(
        ArrivalWave("W_SAME", (f18, f18b)), {"A18": tr_18, "A18B": tr_18b}, env
    )
    assert not rep_same.feasible
    assert rep_same.faf_spacing_violations

    # 3. Turn-on phase: B17 turns onto 17C from y=+1.0 (only 2.45 NM from 18R) co-altitude -> MUST FAIL
    tr_17_turn_coalt = _straight_final_traj(
        "B17T",
        r17,
        t0=0.0,
        s_start_nm=10.0,
        z_start_ft=3_500.0,
        z_end_ft=3_000.0,
        turn_on_offset_y_nm=1.0,
        turn_on_x_nm=-6.0,
    )
    ok_turn_bad, dh_bad, dv_bad, _ = check_pair_separation_wake(
        tr_18, "M", tr_17_turn_coalt, "M", env
    )
    assert not ok_turn_bad, f"Expected turn-on conflict, got dh={dh_bad}, dv={dv_bad}"

    # 4. Turn-on with >= 1,000 ft vertical separation until established, then co-altitude on final -> PASS
    tr_18_low = _straight_final_traj("A18L", r18, t0=0.0, z_start_ft=3_000.0, z_end_ft=2_600.0)
    tr_17_turn_hi = _straight_final_traj(
        "B17H",
        r17,
        t0=0.0,
        s_start_nm=10.0,
        z_start_ft=5_000.0,
        z_end_ft=3_000.0,
        turn_on_offset_y_nm=1.0,
        turn_on_x_nm=-6.0,
    )
    ok_turn_ok, _, _, _ = check_pair_separation_wake(tr_18_low, "M", tr_17_turn_hi, "M", env)
    assert ok_turn_ok


def test_multi_runway_tangent_and_branch_validation() -> None:
    env = make_kdfw_env(("18R", "17C", "13R"))
    for ident, ex, ey in (("18R", -28.0, -24.0), ("17C", -26.0, 28.0), ("13R", -30.0, -20.0)):
        rwy = env.runway_spec(ident)
        nodes = tangent_final(ex, ey, 5.0, 2.5, runway=rwy)
        # Last node must land at rwy's FAF
        assert nodes[-1].x_nm == pytest.approx(rwy.faf_x_nm, abs=1e-6)
        assert nodes[-1].y_nm == pytest.approx(rwy.faf_y_nm, abs=1e-6)
        br = ChartBranch(
            branch_id=f"TEST_{ident}",
            entry_fix="NW",
            nodes=(
                build_edit_geometry(
                    ArrivalFlight("F", "NW", 0.0, ex, ey, 11_000.0, 250.0, runway=ident),
                    EditChain(),
                    rwy.faf_gate,
                    runway=rwy,
                ).nodes
            ),
            runway=ident,
        )
        viols = [
            v
            for v in validate_branch(br, env, max_cas_kt=250.0, min_leg_nm=0.5)
            if v.kind != "keep_out"
        ]
        assert not viols, viols


@pytest.mark.strangetide
def test_dual_runway_4entry_end_to_end_smoke() -> None:
    """Smoke test: Phase 1 + Phase 2 extract + validate + chart replay on KDFW 18R+17C (4 entries)."""
    env = make_kdfw_env(("18R", "17C"), cell_nm=2.0)
    sim = StrangetideSimulator(env)

    # 4 flights entering simultaneously from all 4 corner posts (NW/SW -> 18R, NE/SE -> 17C)
    w0 = ArrivalWave(
        wave_id="DUAL_W0",
        flights=(
            ArrivalFlight("F_NW", "NW", 0.0, -25.0, -28.0, 12_000.0, 250.0, "M", runway="18R"),
            ArrivalFlight("F_NE", "NE", 10.0, -25.0, 29.0, 13_000.0, 250.0, "M", runway="17C"),
            ArrivalFlight("F_SW", "SW", 30.0, 24.0, -29.0, 14_000.0, 255.0, "M", runway="18R"),
            ArrivalFlight("F_SE", "SE", 40.0, 24.0, 30.0, 14_000.0, 255.0, "M", runway="17C"),
        ),
        wind=WindSpec(from_deg=200.0, speed_kt=10.0),
        kind="nominal",
    )
    seq_cfg = SequencerConfig(beam_width=2, cps=2, n_candidates=24, top_k=4, eta_tol_s=35.0, seed=0)
    sol = solve_wave(w0, env, sim, config=seq_cfg)
    assert sol.feasible, sol.feasibility.reasons
    assert {tr.runway for tr in sol.trajectories.values()} == {"18R", "17C"}

    # Phase 1 (tiny smoke) -> Phase 2 extract -> validate -> chart replay
    p1 = run_phase1(
        [w0],
        env,
        sim,
        config=Phase1Config(explore_iters=2, mm_iters=1, lam_final=4.0, min_batch_size=1),
        seq_config=seq_cfg,
    )
    assert w0.wave_id in p1.feasible_wave_ids
    chart = extract_chart(p1, env, sim, replay_prune=False, deconflict_crossings=True)
    assert chart.branch_count == 4
    assert {(b.entry_fix, b.runway) for b in chart.branches} == {
        ("NW", "18R"),
        ("SW", "18R"),
        ("NE", "17C"),
        ("SE", "17C"),
    }
    replay = solve_wave_on_chart(
        w0, chart, env, sim, config=ChartSequencerConfig(turn_in_mode="turn_in_node", beam_width=2)
    )
    assert replay.chart_only_feasible, replay.feasibility.reasons

    # Hand-designed multi-runway chart also validates structurally
    hand = build_hand_designed_merge_chart([w0], env)
    assert hand.branch_count == 8
    struct_viols = [
        v for v in validate_chart(hand, env) if v.kind in ("structure", "final_alignment", "final_length")
    ]
    assert not struct_viols, struct_viols

    # Opposite-direction (North flow 36L+35C) smoke solve
    env_n = make_kdfw_env(("36L", "35C"), cell_nm=2.0)
    sim_n = StrangetideSimulator(env_n)
    wn = ArrivalWave(
        wave_id="NORTH_W0",
        flights=(
            ArrivalFlight("N_SW", "SW", 0.0, -26.0, 26.0, 13_000.0, 250.0, "M", runway="36L"),
            ArrivalFlight("N_SE", "SE", 15.0, -26.0, -28.0, 13_000.0, 250.0, "M", runway="35C"),
        ),
        wind=WindSpec(from_deg=20.0, speed_kt=10.0),
        kind="nominal",
    )
    sol_n = solve_wave(wn, env_n, sim_n, config=seq_cfg)
    assert sol_n.feasible, sol_n.feasibility.reasons
    assert {tr.runway for tr in sol_n.trajectories.values()} == {"36L", "35C"}
    assert set(ALL_CORNER_STREAMS) == {"NW", "SW", "NE", "SE"}


@pytest.mark.strangetide
def test_arrival_near_10k_ft_and_rf_tangent_offset_entry() -> None:
    """Regression: arrivals at 9,200-10,200 ft stay legal & offset entries preserve RF tangency."""
    env = make_kdfw_env(("18R",), cell_nm=2.0)
    sim = StrangetideSimulator(env)
    wind = WindSpec(from_deg=200.0, speed_kt=12.0)

    # 1. Arrivals near 10,000 ft must not climb or cruise-accelerate past 250 kt below 10,000 ft
    for alt_ft, cas_kt in ((9_200.0, 245.0), (9_900.0, 248.0), (10_200.0, 230.0), (10_200.0, 270.0)):
        f = ArrivalFlight("T", "NW", 0.0, -26.0, -26.0, alt_ft, cas_kt, "M")
        tr = sim.simulate_chains_batch(f, [EditChain()], wind)[0]
        assert tr.strangetide_feasible and tr.reached_gate, (alt_ft, cas_kt, tr.status_detail)

    # 2. Offset entry onto an RF-joined branch (IF -> TAN -> JOIN(RF) -> FAF) preserves RF tangency
    ref_flight = ArrivalFlight("REF", "NW", 0.0, -22.7, -30.5, 11_000.0, 250.0, "M")
    ref_nodes = build_edit_geometry(ref_flight, EditChain(), env.faf_gate).nodes
    assert ref_nodes[2].kind == "RF"
    br = ChartBranch(branch_id="NW_B0", entry_fix="NW", nodes=ref_nodes)
    chart = ProcedureChart("rf_offset_test", (br,))

    # Held-out flight enters 5.5 NM away from charted IF at 9,250 ft / 245 kt
    offset_flight = ArrivalFlight("OFF", "NW", 0.0, -26.9, -26.9, 9_250.0, 245.0, "M")
    wave = ArrivalWave("W_OFF", (offset_flight,), wind=wind)
    sol = solve_wave_on_chart(
        wave,
        chart,
        env,
        sim,
        config=ChartSequencerConfig(turn_in_mode="turn_in_node", entry_capture_nm=10.0),
    )
    assert sol.chart_only_feasible, sol.feasibility.reasons

