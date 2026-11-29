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
            incumbent_chains=None,
        ):
            rec = {"wave": wave, "weights": weights, "config": config, "inc": incumbent_chains}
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
    res = p1.run_phase1([wave], ENV, SIM, config=_cfg(explore_iters=1, mm_iters=0))
    tr = res.solutions["W000"].trajectories["W0F0"]
    expected = flight_ops_cost(tr, 90.0, ENV.cost_weights)
    assert expected == pytest.approx(tr.fuel_kg + 1.5 * 10.0 + 15.0)  # includes token cost
    stats = res.motif_archive._buckets[("ENT", 0)][chain_for(1)]
    assert stats.mean_cost == pytest.approx(expected)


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
    cfg = _cfg(explore_iters=2, mm_iters=0)
    a = p1.run_phase1(waves, ENV, SIM, config=cfg)
    b = p1.run_phase1(list(reversed(waves)), ENV, SIM, config=cfg)
    c = p1.run_phase1(waves[2:] + waves[:2], ENV, SIM, config=cfg)
    assert _archive_snapshot(a) == _archive_snapshot(b) == _archive_snapshot(c)
