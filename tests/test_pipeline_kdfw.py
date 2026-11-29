"""End-to-end integration test of Phase 1 + Phase 2 on real KDFW 18R ADS-B data.

Uses the same curated-day filter and wave selection as ``scripts/run_m1_kdfw_experiment.py``
(imported from the script), so the harness code is exercised too. Skips when the demand
files, the seasonal catalog or Strangetide are missing.
"""

from __future__ import annotations

import importlib.util
import math
import sys
from pathlib import Path

import pytest

from mountaincarve.adsb.airports import KDFW
from mountaincarve.adsb.waves import build_waves_from_adsb, make_kdfw_18r_env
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

REPO = Path(__file__).resolve().parents[1]
DEMAND_DIR = REPO / "data" / "adsb" / "KDFW" / "demand"
SCRIPT = REPO / "scripts" / "run_m1_kdfw_experiment.py"
CATALOG = REPO / "output" / "2026-11-29_1053_kdfw_seasonal_demand" / "README.md"
ENTRY_CAPTURE_NM = 9.0  # NW entry scatter reaches 8.7 NM; the 6.0 NM default strands a flight


def _load_script():
    spec = importlib.util.spec_from_file_location("run_m1_kdfw_experiment", SCRIPT)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod  # dataclasses resolve string annotations via sys.modules
    spec.loader.exec_module(mod)
    return mod


def _assert_order_and_spacing(sol_order, trajs, wake_of, env, label: str) -> None:
    """``sequence_order`` is sorted by FAF time and consecutive flights obey the spacing table."""
    times = [trajs[fid].faf_time_s for fid in sol_order]
    assert times == sorted(times), f"{label}: sequence_order is not sorted by FAF time"
    assert set(sol_order) == set(trajs), f"{label}: sequence_order misses flights"
    for a, b in zip(sol_order, sol_order[1:], strict=False):
        need = env.time_sep(wake_of[a], wake_of[b])
        assert trajs[b].faf_time_s - trajs[a].faf_time_s >= need - 1e-6, (
            f"{label}: {a}->{b} spaced {trajs[b].faf_time_s - trajs[a].faf_time_s:.1f}s "
            f"< minimum {need:.0f}s"
        )


@pytest.mark.strangetide
def test_kdfw_m0_and_full_two_phase_pipeline() -> None:
    if not DEMAND_DIR.is_dir() or not list(DEMAND_DIR.glob("*.parquet")):
        pytest.skip("KDFW ADS-B demand parquet files not present")
    if not CATALOG.is_file():
        pytest.skip("seasonal demand catalog not present")
    script = _load_script()
    files, _excluded = script.curated_demand_files(DEMAND_DIR, CATALOG)
    if not files:
        pytest.skip("no curated KDFW demand files present")
    assert all(f.stem not in {"2025-11-12", "2025-11-13"} for f in files)

    env = make_kdfw_18r_env()
    df = script.load_demand_files(files)
    all_waves = build_waves_from_adsb(
        df, KDFW, "18R", env.frame, max_waves=script.MAX_WAVES, max_flights=7
    )
    assert len(all_waves) >= 3
    bench, info = script.select_waves(all_waves)
    assert all(rec["label_ok"] for rec in info["waves"].values())
    assert all({f.entry_fix for f in w.flights} == {"NW", "SW"} for w in bench)
    # small bank for runtime: the densest burst plus the first two nominal waves
    burst = next(w for w in bench if w.kind == "burst")
    nominal = [w for w in bench if w.kind == "nominal"][:2]
    bench = [burst, *nominal]
    sim = StrangetideSimulator(env)
    wake_of = {w.wave_id: {f.flight_id: f.wake for f in w.flights} for w in bench}

    # Milestone 0: unperturbed direct flights violate separation on the (compressed) burst wave
    noms = sim.get_wave_nominals(burst)
    nom_rep = check_wave_feasibility(
        burst, {fid: info_.nominal_traj for fid, info_ in noms.items()}, env
    )
    assert not nom_rep.feasible
    assert len(nom_rep.separation_conflicts) + len(nom_rep.faf_spacing_violations) > 0

    # Milestone 0: prescreen calibration finds feasible candidates and the best is in the top-K
    f0 = nominal[0].flights[0]
    noms_n = sim.get_wave_nominals(nominal[0])
    cands = generate_candidates(f0, 35.0, n_candidates=24)
    cal = calibrate_prescreen(
        f0,
        cands,
        noms_n[f0.flight_id],
        noms_n[f0.flight_id].t_nom_s + 35.0,
        [],
        nominal[0].wind,
        env,
        sim,
        eta_tol_s=35.0,
    )
    assert cal.n_true_feasible > 0
    assert not cal.topk_miss
    assert cal.best_feasible_in_topk is True

    # Free sequencer: realized order sorted by FAF time and respects the spacing table
    seq_cfg = SequencerConfig(
        beam_width=2, cps=2, n_candidates=28, top_k=5, eta_tol_s=35.0, run_1opt=False
    )
    free = [solve_wave(w, env, sim, config=seq_cfg) for w in nominal]
    assert any(s.feasible for s in free)
    for w, s in zip(nominal, free, strict=True):
        if s.feasible:
            _assert_order_and_spacing(
                s.sequence_order, s.trajectories, wake_of[w.wave_id], env, f"free/{w.wave_id}"
            )

    # Phase 1: annealed exploration + fixed-objective MM
    p1 = run_phase1(
        bench,
        env,
        sim,
        config=Phase1Config(explore_iters=2, mm_iters=3, lam_final=10.0, min_batch_size=3),
        seq_config=seq_cfg,
    )
    assert len(p1.mm_wave_ids) >= 2
    assert p1.mm_status in ("full_bank", "subset")
    assert set(p1.mm_wave_ids) | set(p1.excluded_wave_ids) == {w.wave_id for w in bench}
    assert p1.motif_archive.size() > 0
    # independent descent check on the unrounded trace (not the production flag)
    objs = list(p1.mm_objectives)
    assert len(objs) >= 2 and all(math.isfinite(o) for o in objs)
    for a, b in zip(objs, objs[1:], strict=False):
        assert b <= a + 1e-6, f"MM objective rose: {a} -> {b}"
    assert p1.mm_objective_monotone is True
    for wid in p1.mm_wave_ids:
        assert p1.solutions[wid].feasible

    # Phase 2: extraction (one setting everywhere), both streams charted
    chart_cfg = ChartSequencerConfig(beam_width=3, cps=2, entry_capture_nm=ENTRY_CAPTURE_NM)
    chart = extract_chart(p1, env, sim, prune_config=chart_cfg)
    assert {b.entry_fix for b in chart.branches} == {"NW", "SW"}
    assert chart.transition_graph is not None

    served_any = False
    for mode in ("turn_in_node", "turn_in_distance"):
        cfg = ChartSequencerConfig(
            turn_in_mode=mode, beam_width=3, cps=2, entry_capture_nm=ENTRY_CAPTURE_NM
        )
        for w in bench:
            s = solve_wave_on_chart(w, chart, env, sim, config=cfg)
            if not s.chart_only_feasible:
                continue
            served_any = True
            assert s.n_off_chart_interventions == 0
            assert not any(tr.off_chart for tr in s.trajectories.values())
            assert set(s.assigned_levers) == {f.flight_id for f in w.flights}
            assert all(
                lv.branch_id in {b.branch_id for b in chart.branches}
                for lv in s.assigned_levers.values()
            )
            _assert_order_and_spacing(
                s.sequence_order, s.trajectories, wake_of[w.wave_id], env, f"{mode}/{w.wave_id}"
            )
    assert served_any, "no wave served chart-only by the extracted chart in either mode"

    # Hand-designed baseline serves at least one nominal wave chart-only with the same config.
    # (Not every wave: a flight entering at 273 kt below 10,000 ft has no flyable on-chart lever.)
    hand = build_hand_designed_merge_chart(bench, env)
    hand_sols = [solve_wave_on_chart(w, hand, env, sim, config=chart_cfg) for w in nominal]
    served = [(w, s) for w, s in zip(nominal, hand_sols, strict=True) if s.chart_only_feasible]
    assert served, [s.feasibility.reasons[:1] for s in hand_sols]
    for w, hs in served:
        assert set(hs.assigned_levers) == {f.flight_id for f in w.flights}
        assert not any(tr.off_chart for tr in hs.trajectories.values())
        _assert_order_and_spacing(
            hs.sequence_order, hs.trajectories, wake_of[w.wave_id], env, f"hand/{w.wave_id}"
        )

    # Polish never loses a wave the incumbent completed
    pol = polish_chart(chart, bench, env, sim, max_evals=5, step_nm=1.5, config=chart_cfg)
    assert set(pol.initial_complete_wave_ids) <= set(pol.final_complete_wave_ids)
    assert pol.final_complete_waves >= pol.initial_complete_waves
