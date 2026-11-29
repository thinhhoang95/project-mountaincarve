"""End-to-end integration tests of Phase 1 + Phase 2 on real KDFW 18R ADS-B data."""

from __future__ import annotations

from pathlib import Path

import pytest

from mountaincarve.adsb.airports import KDFW
from mountaincarve.adsb.waves import (
    build_waves_from_adsb,
    load_all_demand,
    make_kdfw_18r_env,
    select_benchmark_waves,
)
from mountaincarve.chart.extract import extract_chart
from mountaincarve.chart.polish import polish_chart
from mountaincarve.chart.sequencer import (
    ChartSequencerConfig,
    build_hand_designed_merge_chart,
    solve_wave_on_chart,
)
from mountaincarve.env import check_wave_feasibility
from mountaincarve.inner.candidates import generate_candidates
from mountaincarve.inner.prescreen import calibrate_prescreen
from mountaincarve.inner.sequencer import SequencerConfig, solve_wave
from mountaincarve.inner.simulator import StrangetideSimulator
from mountaincarve.outer.phase1 import run_phase1
from mountaincarve.outer.schedule import Phase1Config

DEMAND_DIR = Path(__file__).resolve().parents[1] / "data" / "adsb" / "KDFW" / "demand"


@pytest.mark.strangetide
def test_kdfw_m0_and_full_two_phase_pipeline() -> None:
    if not DEMAND_DIR.is_dir() or not list(DEMAND_DIR.glob("*.parquet")):
        pytest.skip("KDFW ADS-B demand parquet files not present")

    env = make_kdfw_18r_env()
    df = load_all_demand(DEMAND_DIR)
    all_waves = build_waves_from_adsb(df, KDFW, "18R", env.frame, max_waves=30, max_flights=6)
    assert len(all_waves) >= 3
    bench = select_benchmark_waves(all_waves, n_nominal=2, n_burst=1)
    sim = StrangetideSimulator(env)

    # Milestone 0 check: unperturbed direct flights produce separation conflicts on burst wave
    burst = bench[0]
    noms = sim.get_wave_nominals(burst)
    nom_rep = check_wave_feasibility(
        burst, {fid: info.nominal_traj for fid, info in noms.items()}, env
    )
    assert not nom_rep.feasible
    assert len(nom_rep.separation_conflicts) > 0

    # Milestone 0 check: prescreen calibration runs and finds feasible candidates in top-K
    f0 = burst.flights[0]
    cands = generate_candidates(f0, 35.0, n_candidates=24)
    cal = calibrate_prescreen(
        f0, cands, noms[f0.flight_id], noms[f0.flight_id].t_nom_s + 35.0, [], burst.wind, env, sim, eta_tol_s=35.0
    )
    assert cal.n_true_feasible > 0
    assert not cal.topk_miss

    # Phase 1: Annealed Exploration + Fixed-Objective MM Final Stage
    p1 = run_phase1(
        bench,
        env,
        sim,
        config=Phase1Config(explore_iters=2, mm_iters=3, lam_final=10.0, min_batch_size=3),
        seq_config=SequencerConfig(beam_width=2, cps=2, n_candidates=28, top_k=5, eta_tol_s=35.0, run_1opt=False),
    )
    assert len(p1.feasible_wave_ids) >= 2
    assert p1.mm_objective_monotone
    assert p1.motif_archive.size() > 0

    # Phase 2: Transition-preserving extraction + replay-gated pruning
    chart = extract_chart(p1, env, sim, replay_prune=True, turn_in_mode="turn_in_node")
    assert chart.branch_count >= 2
    assert chart.transition_graph is not None

    # Chart-bound sequencer in both turn_in_node and turn_in_distance modes
    for mode in ("turn_in_node", "turn_in_distance"):
        sols = [
            solve_wave_on_chart(
                w, chart, env, sim, config=ChartSequencerConfig(turn_in_mode=mode, beam_width=2, cps=2)
            )
            for w in bench
        ]
        assert any(s.chart_only_feasible for s in sols)

    # Hand-designed merge baseline
    hand = build_hand_designed_merge_chart(bench, env)
    hand_sol = solve_wave_on_chart(
        bench[-1], hand, env, sim, config=ChartSequencerConfig(turn_in_mode="turn_in_node", beam_width=2)
    )
    assert hand_sol.chart_only_feasible

    # Optional geometry polish must never degrade complete chart-only wave count
    pol = polish_chart(chart, bench, env, sim, max_evals=5, step_nm=1.5)
    assert pol.final_complete_waves >= pol.initial_complete_waves
