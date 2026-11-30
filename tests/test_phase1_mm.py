"""Phase 1 outer loop with a fake inner solver (no Strangetide)."""

from __future__ import annotations

import math
from types import SimpleNamespace

import numpy as np
import pytest

from mountaincarve.env import (
    ArrivalFlight,
    ArrivalWave,
    FeasibilityReport,
    OpsCostWeights,
    Trajectory4D,
    flight_ops_cost,
)
from mountaincarve.grid import Grid3D
from mountaincarve.inner.grammar import EditChain, Vector
from mountaincarve.inner.sequencer import WaveSolution
from mountaincarve.outer import phase1 as p1
from mountaincarve.outer.schedule import Phase1Config
from mountaincarve.penalty import GaussianSmoother, PenaltyParams, penalty_value

GRID = Grid3D(x0=0.0, y0=0.0, cell_nm=1.0, nx=6, ny=4, z_edges=(0.0, 10_000.0))
ENV = SimpleNamespace(grid=GRID, cost_weights=OpsCostWeights())
SIM = SimpleNamespace(
    get_wave_nominals=lambda wave: {
        f.flight_id: SimpleNamespace(t_nom_s=90.0) for f in wave.flights
    }
)
N_ROWS = 4


def make_wave(i: int, n_flights: int = 1) -> ArrivalWave:
    fl = tuple(
        ArrivalFlight(
            flight_id=f"W{i}F{k}",
            entry_fix="ENT",
            entry_time_s=0.0,
            entry_x_nm=0.0,
            entry_y_nm=0.0,
            entry_alt_ft=5000.0,
            entry_cas_kt=200.0,
        )
        for k in range(n_flights)
    )
    return ArrivalWave(wave_id=f"W{i:03d}", flights=fl)


def chain_for(row: int) -> EditChain:
    return EditChain(tokens=(Vector(0.0, 20.0, 2.0 + row),))


def row_of(chain: EditChain) -> int:
    return int(round(chain.tokens[0].dist_nm - 2.0))  # type: ignore[union-attr]


def solution(wave: ArrivalWave, row: int, w: np.ndarray | None, extra_fuel: float = 0.0):
    trs, chains = {}, {}
    drho = GRID.zeros()
    j = 0.0
    for k, f in enumerate(wave.flights):
        r = (row + k) % N_ROWS
        xyz = np.column_stack(
            [np.linspace(0.5, 5.5, 6), np.full(6, r + 0.5), np.full(6, 5000.0)]
        )
        tr = Trajectory4D(
            flight_id=f.flight_id,
            t_s=np.linspace(0.0, 100.0, 6),
            xyz=xyz,
            cas_kt=np.full(6, 180.0),
            fuel_kg=100.0 + 10.0 * r + extra_fuel,
            faf_time_s=100.0,
            n_tokens=1,
        )
        trs[f.flight_id] = tr
        chains[f.flight_id] = chain_for(r)
        drho = drho + GRID.occupancy(xyz)
        j += flight_ops_cost(tr, 90.0, ENV.cost_weights)
    sur = j + (float(np.vdot(w, drho)) if w is not None else 0.0)
    return WaveSolution(
        wave_id=wave.wave_id,
        feasible=True,
        trajectories=trs,
        chains=chains,
        feasibility=FeasibilityReport(feasible=True),
        j_ops=j,
        drho=drho,
        surrogate=sur,
        sequence_order=tuple(f.flight_id for f in wave.flights),
    )


def infeasible(wave: ArrivalWave) -> WaveSolution:
    return WaveSolution(
        wave_id=wave.wave_id,
        feasible=False,
        trajectories={},
        chains={},
        feasibility=FeasibilityReport(feasible=False, reasons=("fake",)),
        j_ops=math.inf,
        drho=GRID.zeros(),
        surrogate=math.inf,
        sequence_order=(),
    )


def best_row(wave, w):
    w = w if w is not None else GRID.zeros()
    return int(np.argmin([solution(wave, r, w).surrogate for r in range(N_ROWS)]))


@pytest.fixture
def calls(monkeypatch):
    log: list[dict] = []

    def install(fn):
        def wrapped(
            wave, env, sim, weights=None, *, motif_archive=None, config=None,
            incumbent_chains=None, donors=(),
        ):
            rec = {
                "wave": wave,
                "weights": weights,
                "config": config,
                "inc": incumbent_chains,
                "donors": donors,
            }
            log.append(rec)
            return fn(wave, weights, config, motif_archive, len(log))

        monkeypatch.setattr(p1, "solve_wave", wrapped)
        return log

    return install


def _cfg(**kw) -> Phase1Config:
    base = dict(
        explore_iters=3, mm_iters=4, lam_final=12.0, min_batch_size=8,
        mm_rho_tol=0.0, mm_obj_tol=-1e9,
    )
    base.update(kw)
    return Phase1Config(**base)


def _true_objective(res: p1.Phase1Result) -> float:
    """Recompute the MM objective from accepted trajectories only."""
    sols = [res.solutions[w] for w in res.mm_wave_ids]
    rho = GRID.zeros()
    js = []
    for s in sols:
        d = GRID.zeros()
        j = 0.0
        for tr in s.trajectories.values():
            d = d + GRID.occupancy(tr.xyz)
            j += flight_ops_cost(tr, 90.0, ENV.cost_weights)
        rho = rho + d
        js.append(j)
    rho = rho / len(sols)
    return float(np.mean(js)) + 12.0 * float(np.sum((rho + 0.05) ** 0.5))


def test_mm_true_objective_never_increases(calls) -> None:
    waves = [make_wave(i, 2) for i in range(8)]
    counts = {"bad": 0, "infeas": 0}

    def fn(wave, w, config, archive, n):
        rng = np.random.default_rng(config.seed)
        u = rng.random()
        if u < 0.2:
            counts["infeas"] += 1
            return infeasible(wave)
        if u < 0.65:
            counts["bad"] += 1
            return solution(
                wave, int(rng.integers(N_ROWS)), w, extra_fuel=float(rng.uniform(0, 40))
            )
        return solution(wave, best_row(wave, w), w)

    calls(fn)
    objs = []
    for k in range(0, 7):
        res = p1.run_phase1(waves, ENV, SIM, config=_cfg(mm_iters=k))
        objs.append(_true_objective(res))
        if res.mm_objectives:
            assert objs[-1] == pytest.approx(res.mm_objectives[-1], rel=1e-9)
    assert counts["bad"] > 0 and counts["infeas"] > 0
    assert all(b <= a + 1e-9 for a, b in zip(objs, objs[1:], strict=False)), objs
    assert objs[-1] < objs[0]  # the test is not vacuous


def test_exploration_keeps_best_feasible_not_latest(calls) -> None:
    waves = [make_wave(0), make_wave(1)]
    seq = {"W000": [100.0, 5.0, 60.0, 90.0], "W001": [50.0, 70.0, 10.0, 80.0]}
    n_seen = {"W000": 0, "W001": 0}

    def fn(wave, w, config, archive, n):
        i = n_seen[wave.wave_id]
        n_seen[wave.wave_id] += 1
        return solution(wave, 0, w, extra_fuel=seq[wave.wave_id][i])

    calls(fn)
    res = p1.run_phase1(waves, ENV, SIM, config=_cfg(explore_iters=4, mm_iters=0))
    base = solution(waves[0], 0, None).j_ops
    assert res.solutions["W000"].j_ops == pytest.approx(base + 5.0)
    assert res.solutions["W001"].j_ops == pytest.approx(base + 10.0)


def test_priced_exploration_hands_a_more_expensive_shared_route_to_mm(calls) -> None:
    waves = [make_wave(i) for i in range(5)]
    def fn(wave, weights, config, archive, n):
        # One aircraft starts on its own row. Joining the other four costs
        # extra fuel but saves more in the empty-cell toll at the current price.
        row = 1 if wave == waves[0] and n <= len(waves) else 0
        return solution(wave, row, weights, extra_fuel=12 if wave == waves[0] and row == 0 else 0)

    log = calls(fn)
    cfg = _cfg(explore_iters=2, mm_iters=1, sigma_end_nm=0)
    res = p1.run_phase1(waves, ENV, SIM, config=cfg)
    assert log[2*len(waves)]["inc"] == {waves[0].flights[0].flight_id: chain_for(0)}
    assert res.solutions[waves[0].wave_id].j_ops > solution(waves[0], 1, None).j_ops


def test_unsolved_waves_retried_zero_toll_then_widened(calls) -> None:
    waves = [make_wave(0), make_wave(1), make_wave(2)]
    base_beam = 3

    def fn(wave, w, config, archive, n):
        if wave.wave_id == "W002":
            return infeasible(wave)
        if wave.wave_id == "W001" and config.beam_width <= base_beam:
            return infeasible(wave)
        return solution(wave, 0, w)

    log = calls(fn)
    res = p1.run_phase1(waves, ENV, SIM, config=_cfg(mm_iters=2))
    assert res.mm_wave_ids == ("W000", "W001")
    assert res.excluded_wave_ids == ("W002",)
    assert res.infeasible_wave_ids == ("W002",)
    assert res.mm_status == "subset"
    # retry sequence for W001: zero toll (None) then widened (None, bigger config, new seed)
    w1 = [c for c in log if c["wave"].wave_id == "W001"]
    retries = [c for c in w1 if c["weights"] is None]
    assert len(retries) == 2
    assert retries[0]["config"].beam_width == base_beam
    assert retries[1]["config"].beam_width > base_beam
    assert retries[1]["config"].n_candidates > retries[0]["config"].n_candidates
    assert retries[0]["config"].seed != retries[1]["config"].seed
    # no MM call ever touches the excluded wave
    last_w2 = [i for i, c in enumerate(log) if c["wave"].wave_id == "W002"][-1]
    assert all(c["wave"].wave_id != "W002" for c in log[last_w2 + 1 :])
    # MM rows: cohort counts, exclusion reported separately
    mm_rows = [r for r in res.history if r.stage == "mm"]
    assert mm_rows and all(
        r.n_waves_eval == 2 and r.n_feasible == 2 and r.n_infeasible == 0 and r.n_excluded == 1
        for r in mm_rows
    )


def test_full_bank_status_and_trace(calls) -> None:
    waves = [make_wave(i) for i in range(3)]
    calls(lambda wave, w, config, archive, n: solution(wave, best_row(wave, w), w))
    res = p1.run_phase1(waves, ENV, SIM, config=_cfg())
    assert res.mm_status == "full_bank"
    assert res.mm_wave_ids == tuple(w.wave_id for w in waves)
    assert len(res.mm_objectives) >= 2
    assert res.mm_objective_monotone is True


def test_monotone_flag_not_vacuous(calls) -> None:
    waves = [make_wave(i) for i in range(3)]
    calls(lambda wave, w, config, archive, n: infeasible(wave))
    res = p1.run_phase1(waves, ENV, SIM, config=_cfg())
    assert res.mm_status == "not_run"
    assert res.mm_wave_ids == () and len(res.excluded_wave_ids) == 3
    assert res.mm_objective_monotone is None
    assert res.mm_objectives == ()


def test_monotone_none_when_no_mm_iteration(calls) -> None:
    calls(lambda wave, w, config, archive, n: solution(wave, 0, w))
    res = p1.run_phase1([make_wave(0)], ENV, SIM, config=_cfg(mm_iters=0))
    assert res.mm_status == "not_run"
    assert len(res.mm_objectives) == 1
    assert res.mm_objective_monotone is None


def test_penalty_excess_removes_empty_grid_constant(calls) -> None:
    calls(lambda wave, w, config, archive, n: solution(wave, 0, w))
    res = p1.run_phase1([make_wave(0), make_wave(1)], ENV, SIM, config=_cfg())
    const = 12.0 * GRID.zeros().size * 0.05**0.5
    mm = [r for r in res.history if r.stage == "mm"]
    assert mm
    for r in mm:
        assert r.penalty_excess == pytest.approx(r.penalty - const)
        assert r.penalty_excess < r.penalty
    for r in res.history:
        p = PenaltyParams(lam=r.lam, alpha=r.alpha, eps=r.eps)
        sm = GaussianSmoother(r.sigma_nm / GRID.cell_nm) if r.sigma_nm > 0 else None
        zero = penalty_value(GRID.zeros(), p, sm)
        assert r.penalty_excess == pytest.approx(r.penalty - zero)


def test_exploration_row_failed_vs_retained(calls) -> None:
    waves = [make_wave(0), make_wave(1)]
    n_seen = {"W000": 0, "W001": 0}

    def fn(wave, w, config, archive, n):
        i = n_seen[wave.wave_id]
        n_seen[wave.wave_id] += 1
        if wave.wave_id == "W001" and i == 1:  # fails 2nd time, had a feasible 1st time
            return infeasible(wave)
        return solution(wave, 0, w)

    calls(fn)
    res = p1.run_phase1(waves, ENV, SIM, config=_cfg(explore_iters=3, mm_iters=0))
    rows = [r for r in res.history if r.stage.startswith("explore")]
    assert [r.n_infeasible for r in rows] == [0, 1, 0]
    assert [r.n_failed_retained for r in rows] == [0, 1, 0]
    assert rows[1].n_waves_eval == 2 and rows[1].n_feasible == 1


def test_seeds_are_unique_across_waves_iterations_and_retries(calls) -> None:
    waves = [make_wave(i) for i in range(150)]

    def fn(wave, w, config, archive, n):
        if wave.wave_id in ("W007", "W120"):
            return infeasible(wave)
        return solution(wave, 0, w)

    log = calls(fn)
    p1.run_phase1(waves, ENV, SIM, config=_cfg(explore_iters=4, mm_iters=2, min_batch_size=150))
    seeds = [c["config"].seed for c in log]
    assert len(seeds) == len(set(seeds)), "seed collision"


def test_motif_cost_uses_flight_ops_cost(calls) -> None:
    wave = make_wave(0)
    calls(lambda wv, w, config, archive, n: solution(wv, 1, w))
    res = p1.run_phase1(
        [wave], ENV, SIM, config=_cfg(explore_iters=1, mm_iters=0, motif_structural_only=False)
    )
    tr = res.solutions["W000"].trajectories["W0F0"]
    expected = flight_ops_cost(tr, 90.0, ENV.cost_weights)
    assert expected == pytest.approx(tr.fuel_kg + 1.5 * 10.0 + 15.0)  # includes token cost
    stats = res.motif_archive._buckets[("ENT", 0)][chain_for(1)]
    assert stats.mean_cost == pytest.approx(expected)


def test_motif_archive_excludes_tactical_vectors_by_default(calls) -> None:
    wave = make_wave(0)
    calls(lambda wv, w, config, archive, n: solution(wv, 1, w))
    res = p1.run_phase1([wave], ENV, SIM, config=_cfg(explore_iters=1, mm_iters=0))
    assert res.motif_archive.size() == 0


def test_intercept_reuse_generates_shared_fix_candidates_and_compiles() -> None:
    from mountaincarve.inner.candidates import DonorRoute, generate_candidates
    from mountaincarve.inner.grammar import Fix
    from mountaincarve.inner.simulator import build_edit_geometry
    from mountaincarve.monitor.serialize import chain_view

    flight = ArrivalFlight(
        flight_id="f_far",
        entry_fix="NW",
        entry_time_s=0.0,
        entry_x_nm=-33.4,
        entry_y_nm=-18.2,
        entry_alt_ft=11000.0,
        entry_cas_kt=250.0,
    )
    donor = DonorRoute(
        entry_fix="NW",
        fixes=(Fix(-24.0, -24.0), Fix(-18.0, -15.0), Fix(-12.0, -6.0)),
        s_join_nm=6.0,
        support=10,
    )
    cands = generate_candidates(
        flight,
        45.0,
        rng=np.random.default_rng(0),
        n_candidates=32,
        donors=(donor,),
    )
    fix_cands = [c for c in cands if any(isinstance(s, Fix) for s in c.structural)]
    assert fix_cands, "expected intercept-and-reuse Fix candidates"
    geom = build_edit_geometry(flight, fix_cands[0])
    assert geom.valid
    view = chain_view(fix_cands[0])
    assert any(t["kind"] == "Fix" for t in view["tokens"])


def _archive_snapshot(res: p1.Phase1Result):
    return {
        k: {repr(c): (s.uses, round(s.total_cost, 9), s.last_iter) for c, s in b.items()}
        for k, b in res.motif_archive._buckets.items()
    }


def test_archive_independent_of_wave_order_within_iteration(calls) -> None:
    waves = [make_wave(i) for i in range(6)]

    def fn(wave, w, config, archive, n):
        # Result depends only on the wave and the archive snapshot it sees.
        idx = int(wave.wave_id[1:])
        seen = archive.query("ENT", 10.0) if archive is not None else []
        row = row_of(seen[0]) if seen else idx % N_ROWS
        return solution(wave, row, w, extra_fuel=float(idx))

    calls(fn)
    cfg = _cfg(explore_iters=2, mm_iters=0, motif_structural_only=False)
    a = p1.run_phase1(waves, ENV, SIM, config=cfg)
    b = p1.run_phase1(list(reversed(waves)), ENV, SIM, config=cfg)
    c = p1.run_phase1(waves[2:] + waves[:2], ENV, SIM, config=cfg)
    assert _archive_snapshot(a) == _archive_snapshot(b) == _archive_snapshot(c)


def test_exact_objective_pass_accepts_true_improvement_rejected_by_surrogate() -> None:
    """A move can raise the tangent MM upper bound yet lower the exact concave objective."""
    from mountaincarve.penalty import mm_accept, mm_weights

    waves = [make_wave(0), make_wave(1)]
    params = PenaltyParams(lam=12.0, alpha=0.5, eps=0.05)
    # Both waves start on row 0 (j_ops = 100 each -> mean 100); row 1 has extra_fuel = -18
    # (cheaper fuel, occupies 6 new empty cells with slope w_0 = 12 * 0.5 / sqrt(0.05) ~= 26.83/cell).
    # Tangent surrogate penalty for moving W0 to row 1 is ~6 * 26.83 = +161 >> -18 fuel saving,
    # so mm_accept rejects it. Exact bank objective delta for moving W0 to row 1:
    # fuel delta = -9.0, exact penalty delta = 12 * 6 * ((0.55^0.5 - 1.05^0.5) + (0.55^0.5 - 0.05^0.5))
    # = 72 * (-0.283 + 0.518) = +16.9... so with extra_fuel=-40, mean fuel delta = -20 -> net -3.1!
    w0_r0 = solution(waves[0], 0, None, extra_fuel=0.0)
    w1_r0 = solution(waves[1], 0, None, extra_fuel=0.0)
    w0_r1 = solution(waves[0], 1, None, extra_fuel=-40.0)

    rho0 = 0.5 * (w0_r0.drho + w1_r0.drho)
    w_k = mm_weights(rho0, params, None)
    assert not mm_accept(True, w0_r1.j_ops, w0_r1.drho, w0_r0.j_ops, w0_r0.drho, w_k)

    obj0 = 0.5 * (w0_r0.j_ops + w1_r0.j_ops) + penalty_value(rho0, params, None)
    accepted = {"W000": w0_r0, "W001": w1_r0}
    archive = {"W000": [w0_r0, w0_r1], "W001": [w1_r0]}
    rho1, n_upd, wids = p1.exact_objective_pass(waves, accepted, archive, params, None)
    obj1 = 0.5 * (accepted["W000"].j_ops + accepted["W001"].j_ops) + penalty_value(rho1, params, None)

    assert n_upd == 1
    assert wids == ["W000"]
    assert accepted["W000"] is w0_r1
    assert obj1 < obj0 - 0.5

