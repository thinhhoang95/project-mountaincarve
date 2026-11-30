"""Inner sequencer: realized-order CPS, separation-floor targeting, crossing-aware search."""

from __future__ import annotations

import math
from collections.abc import Sequence

import numpy as np
import pytest

import mountaincarve.inner.sequencer as seq
from mountaincarve.adsb.waves import make_kdfw_18r_env
from mountaincarve.env import (
    ArrivalFlight,
    ArrivalWave,
    TmaEnvironment,
    Trajectory4D,
    WindSpec,
    check_faf_gate,
    count_coaltitude_crossings,
)
from mountaincarve.inner.grammar import EditChain, Speed
from mountaincarve.inner.prescreen import PrescreenResult
from mountaincarve.inner.sequencer import SequencerConfig, solve_wave
from mountaincarve.inner.simulator import (
    NominalFlightInfo,
    StrangetideSimulator,
    build_edit_geometry,
)

ENV = make_kdfw_18r_env(include_keepouts=False)
NO_WIND = WindSpec(from_deg=0.0, speed_kt=0.0, upper_from_deg=0.0, upper_speed_kt=0.0)
SEP_MM = ENV.time_sep("M", "M")  # 85 s


# --------------------------------------------------------------------------------------
# Fake simulators
# --------------------------------------------------------------------------------------


def _dense_traj(
    fid: str,
    xy: np.ndarray,
    faf_time_s: float,
    alt_of_s,
    *,
    fuel_kg: float,
    n_tokens: int = 0,
    t0_s: float = 0.0,
) -> Trajectory4D:
    """Constant-ground-speed trajectory along polyline ``xy`` (ends at the FAF), ~0.1 NM samples."""
    seg = np.hypot(*np.diff(xy, axis=0).T)
    cum = np.concatenate(([0.0], np.cumsum(seg)))
    total = float(cum[-1])
    s = np.unique(np.concatenate((np.arange(0.0, total, 0.1), cum, [total])))
    x = np.interp(s, cum, xy[:, 0])
    y = np.interp(s, cum, xy[:, 1])
    z = np.array([alt_of_s(v, total) for v in s], dtype=float)
    cas = 230.0 + (180.0 - 230.0) * s / total
    t = t0_s + (faf_time_s - t0_s) * s / total
    return Trajectory4D(
        flight_id=fid,
        t_s=t,
        xyz=np.column_stack([x, y, z]),
        cas_kt=cas,
        fuel_kg=fuel_kg,
        faf_time_s=float(t[-1]),
        n_tokens=n_tokens,
    )


def _scripted_traj(
    fid: str,
    upstream: Sequence[tuple[float, float]],
    faf_time_s: float,
    alt_up_ft: float,
    fuel_kg: float,
    t0_s: float = 0.0,
) -> Trajectory4D:
    """Upstream path ending at (-6, 0), then a 6 NM final; ``alt_up_ft`` held until the join."""
    xy = np.array([*upstream, (0.0, 0.0)], dtype=float)

    def alt(s: float, total: float) -> float:
        s_join = total - 6.0
        if s <= s_join:
            return alt_up_ft
        return alt_up_ft + (3000.0 - alt_up_ft) * (s - s_join) / 6.0

    return _dense_traj(fid, xy, faf_time_s, alt, fuel_kg=fuel_kg, t0_s=t0_s)


class ScriptedSim:
    """Returns hand-written trajectories keyed by ``(flight_id, chain)``."""

    def __init__(
        self,
        noms: dict[str, NominalFlightInfo],
        table: dict[tuple[str, EditChain], Trajectory4D],
    ) -> None:
        self.noms = noms
        self.table = table

    def get_wave_nominals(self, wave: ArrivalWave) -> dict[str, NominalFlightInfo]:
        return self.noms

    def simulate_chains_batch(self, flight, chains, wind):
        return [self.table[(flight.flight_id, ch)] for ch in chains]


class KinematicSim:
    """Kinematic stand-in for Strangetide built on the real edit-chain route geometry."""

    def __init__(self, env: TmaEnvironment) -> None:
        self.env = env
        self._noms: dict[str, NominalFlightInfo] = {}

    def _fly(self, flight: ArrivalFlight, chain: EditChain) -> Trajectory4D:
        geom = build_edit_geometry(flight, chain, self.env.faf_gate)
        xy = geom.polyline_xy
        gs_kt = geom.target_cas_kt
        total = float(np.hypot(*np.diff(xy, axis=0).T).sum())
        faf_t = flight.entry_time_s + total / gs_kt * 3600.0

        def alt(s: float, tot: float) -> float:
            return flight.entry_alt_ft + (3000.0 - flight.entry_alt_ft) * s / tot

        tr = _dense_traj(
            flight.flight_id,
            xy,
            faf_t,
            alt,
            fuel_kg=0.4 * total + 5.0 * chain.n_tokens,
            n_tokens=chain.n_tokens,
            t0_s=flight.entry_time_s,
        )
        return tr

    def get_wave_nominals(self, wave: ArrivalWave) -> dict[str, NominalFlightInfo]:
        for f in wave.flights:
            if f.flight_id not in self._noms:
                nom = self._fly(f, EditChain())
                self._noms[f.flight_id] = NominalFlightInfo(
                    f.flight_id,
                    nom,
                    nom.faf_time_s,
                    nom.faf_time_s * 0.85,
                    nom.faf_time_s + 400.0,
                )
        return {f.flight_id: self._noms[f.flight_id] for f in wave.flights}

    def simulate_chains_batch(self, flight, chains, wind):
        return [self._fly(flight, ch) for ch in chains]


def _flight(fid: str, x: float = -30.0, y: float = 20.0, t: float = 0.0) -> ArrivalFlight:
    return ArrivalFlight(fid, "E", t, x, y, 11_000.0, 260.0)


def _info(fid: str, nom: TrajectoryLike, t_nom: float, t_min: float, t_max: float):
    return NominalFlightInfo(fid, nom, t_nom, t_min, t_max)


TrajectoryLike = Trajectory4D


def _chain(k: int) -> EditChain:
    """Distinct, hashable label chain."""
    return EditChain(tokens=(Speed(0.0, 200.0 + k),))


def _patch_candidates(monkeypatch: pytest.MonkeyPatch, plan) -> None:
    """``plan(flight_id, call_index) -> list[EditChain]`` replaces candidate generation."""
    calls: dict[str, int] = {}

    def fake(flight, dt_req, **_kw):
        k = calls.get(flight.flight_id, 0)
        calls[flight.flight_id] = k + 1
        return list(plan(flight.flight_id, k))

    monkeypatch.setattr(seq, "generate_candidates", fake)


def _wave(*fids: str) -> ArrivalWave:
    return ArrivalWave("w", tuple(_flight(f) for f in fids), wind=NO_WIND)


# Non-conflicting scripted routes (distinct upstream altitudes keep them vertically apart)
PATH_A = [(-40.0, -20.0), (-6.0, 0.0)]
PATH_B = [(-40.0, 20.0), (-6.0, 0.0)]
PATH_B_CROSS = [(-40.0, -5.0), (-20.0, -12.0), (-6.0, 0.0)]  # crosses PATH_A laterally


def _rank_ok(sol, fcfs: list[str], cps: int) -> bool:
    return all(
        abs(pos - (fcfs.index(fid) + 1)) <= cps
        for pos, fid in enumerate(sol.sequence_order, start=1)
    )


# --------------------------------------------------------------------------------------
# Sanity of the fakes
# --------------------------------------------------------------------------------------


def test_fake_trajectories_pass_gate() -> None:
    tr = _scripted_traj("A", PATH_A, 1000.0, 5000.0, 100.0)
    assert check_faf_gate(tr, ENV.faf_gate) == []
    kin = KinematicSim(ENV)
    for ch in (EditChain(), _chain(10)):
        assert check_faf_gate(kin._fly(_flight("K"), ch), ENV.faf_gate) == []


# --------------------------------------------------------------------------------------
# H01: CPS on realized FAF order
# --------------------------------------------------------------------------------------


def _two_flight_sim(b_cands: dict[EditChain, tuple[float, float, list]]) -> ScriptedSim:
    """A (nom 1000) and B (nom 1050); ``b_cands``: chain -> (faf_time, fuel, upstream path)."""
    ca = _chain(0)
    tr_a = _scripted_traj("A", PATH_A, 1000.0, 5000.0, 100.0)
    table = {("A", ca): tr_a}
    for ch, (t, fuel, path) in b_cands.items():
        table[("B", ch)] = _scripted_traj("B", path, t, 3000.0 if path is PATH_B else 5000.0, fuel)
    tr_b0 = _scripted_traj("B", PATH_B, 1050.0, 3000.0, 100.0)
    noms = {
        "A": _info("A", tr_a, 1000.0, 800.0, 1400.0),
        "B": _info("B", tr_b0, 1050.0, 700.0, 1400.0),
    }
    return ScriptedSim(noms, table)


def test_h01_beam_candidate_must_land_after_scheduled_leaders(monkeypatch) -> None:
    c_early, c_late = _chain(1), _chain(2)
    # c_early lands 120 s *ahead* of A (legal pairwise, cheaper) but B is placed after A.
    sim = _two_flight_sim({c_early: (880.0, 60.0, PATH_B), c_late: (1100.0, 100.0, PATH_B)})
    _patch_candidates(monkeypatch, lambda fid, k: [_chain(0)] if fid == "A" else [c_early, c_late])
    cfg = SequencerConfig(cps=0, disable_prescreen=True, run_1opt=False, beam_width=2)
    sol = solve_wave(_wave("A", "B"), ENV, sim, config=cfg)  # type: ignore[arg-type]
    assert sol.feasible, sol.feasibility.reasons
    assert sol.sequence_order == ("A", "B")
    ta, tb = sol.trajectories["A"].faf_time_s, sol.trajectories["B"].faf_time_s
    assert tb >= ta + SEP_MM
    assert sol.chains["B"] == c_late


def test_feasible_wave_incumbent_survives_greedy_pruning(monkeypatch) -> None:
    early, late = _chain(0), _chain(1)
    sim = _two_flight_sim({late: (1100.0, 100.0, PATH_B)})
    # The cheaper A delays B beyond every verified B candidate. Beam width one
    # drops the complete incumbent's prefix.
    cheap = _chain(2)
    sim.table["A", early] = _scripted_traj("A", PATH_A, 1000, 5000, 800)
    sim.table["A", cheap] = _scripted_traj("A", PATH_A, 1080, 5000, 1)
    _patch_candidates(monkeypatch, lambda fid, k: [cheap, early] if fid == "A" else [late])
    cfg = SequencerConfig(cps=0, beam_width=1, disable_prescreen=True, run_1opt=False)
    inc = {"A": early, "B": late}
    assert not solve_wave(_wave("A", "B"), ENV, sim, config=cfg).feasible
    sol = solve_wave(_wave("A", "B"), ENV, sim, config=cfg, incumbent_chains=inc)
    assert sol.feasible and sol.chains == inc


def test_h01_one_opt_cannot_cross_neighbours(monkeypatch) -> None:
    c_beam, c_cross = _chain(1), _chain(2)
    sim = _two_flight_sim({c_beam: (1100.0, 100.0, PATH_B), c_cross: (850.0, 100.0, PATH_B)})

    def plan(fid: str, k: int) -> list[EditChain]:
        if fid == "A":
            return [_chain(0)]
        return [c_beam] if k == 0 else [c_cross]

    _patch_candidates(monkeypatch, plan)
    cfg = SequencerConfig(cps=0, disable_prescreen=True, run_1opt=True, n_1opt_flights=2)
    sol = solve_wave(_wave("A", "B"), ENV, sim, config=cfg)  # type: ignore[arg-type]
    assert sol.chains["B"] == c_beam  # the cheaper replacement jumps ahead of A: rejected
    assert sol.sequence_order == ("A", "B")
    assert sol.trajectories["B"].faf_time_s == pytest.approx(1100.0, abs=0.2)
    assert sol.feasible


def test_h01_sequence_order_is_realized_order_and_cps_checked() -> None:
    trajs = {
        "a": _scripted_traj("a", PATH_A, 1000.0, 5000.0, 1.0),
        "b": _scripted_traj("b", PATH_B, 1200.0, 3000.0, 1.0),
        "c": _scripted_traj("c", PATH_B, 900.0, 3000.0, 1.0),
    }
    assert seq._realized_order(trajs) == ("c", "a", "b")
    fcfs = {"a": 1, "b": 2, "c": 3}
    assert seq._realized_cps_violations(trajs, fcfs, 2) == []
    viol = seq._realized_cps_violations(trajs, fcfs, 1)
    assert len(viol) == 1 and viol[0].startswith("c:")  # c: realized 1 vs FCFS 3


def test_h01_acceptance_marks_wave_infeasible_on_cps_violation(monkeypatch) -> None:
    sim = _two_flight_sim({_chain(1): (1100.0, 100.0, PATH_B)})
    _patch_candidates(monkeypatch, lambda fid, k: [_chain(0)] if fid == "A" else [_chain(1)])
    monkeypatch.setattr(seq, "_realized_cps_violations", lambda *a, **k: ["B: forced"])
    cfg = SequencerConfig(cps=0, disable_prescreen=True, run_1opt=False)
    sol = solve_wave(_wave("A", "B"), ENV, sim, config=cfg)  # type: ignore[arg-type]
    assert not sol.feasible
    assert not sol.feasibility.feasible
    assert any("CPS realized-order violation" in r for r in sol.feasibility.reasons)
    assert math.isinf(sol.j_ops)


# --------------------------------------------------------------------------------------
# H2: real separation floor instead of an "allow early" flag
# --------------------------------------------------------------------------------------


def test_h2_prescreen_gets_separation_floor(monkeypatch) -> None:
    c_a, c_b = _chain(0), _chain(1)
    sim = _two_flight_sim({c_b: (1100.0, 100.0, PATH_B)})
    _patch_candidates(monkeypatch, lambda fid, k: [c_a] if fid == "A" else [c_b])
    calls: list[tuple[str, dict]] = []

    def spy(flight, chains, *args, **kw):
        calls.append((flight.flight_id, kw))
        surv = [
            PrescreenResult(ch, None, 0.0, 0.0, 0.0, 0.0, 0.0, False, True)  # type: ignore[arg-type]
            for ch in chains
        ]
        return surv, []

    monkeypatch.setattr(seq, "prescreen_candidates", spy)
    cfg = SequencerConfig(cps=0, run_1opt=True, n_1opt_flights=2)
    sol = solve_wave(_wave("A", "B"), ENV, sim, config=cfg)  # type: ignore[arg-type]
    ta = sol.trajectories["A"].faf_time_s
    assert calls
    for fid, kw in calls:
        assert kw.get("allow_earlier_than_slot") is None  # no blanket "no early arrivals"
        assert "t_floor_s" in kw
        if fid == "A":
            assert kw["t_floor_s"] is None  # nothing ahead of A
        else:
            assert kw["t_floor_s"] == pytest.approx(ta + SEP_MM)  # B: floor from leader A


# --------------------------------------------------------------------------------------
# H3 / M03: crossings in the search objective
# --------------------------------------------------------------------------------------


def _crossing_sim(save_kg: float, *, same_call: bool):
    """B's route crosses A's co-altitude. The crossing candidate saves ``save_kg`` of fuel."""
    c_a, c_clear, c_cross = _chain(0), _chain(1), _chain(2)
    tr_a = _scripted_traj("A", PATH_A, 1000.0, 5000.0, 100.0)
    tr_clear = _scripted_traj("B", PATH_B, 1100.0, 3000.0, 200.0, 600.0)
    tr_cross = _scripted_traj("B", PATH_B_CROSS, 1100.0, 5000.0, 200.0 - save_kg, 600.0)
    assert count_coaltitude_crossings([tr_a, tr_cross], 1000.0, 4.5) == 1
    assert count_coaltitude_crossings([tr_a, tr_clear], 1000.0, 4.5) == 0
    noms = {
        "A": _info("A", tr_a, 1000.0, 800.0, 1400.0),
        "B": _info("B", tr_clear, 1050.0, 700.0, 1400.0),
    }
    table = {("A", c_a): tr_a, ("B", c_clear): tr_clear, ("B", c_cross): tr_cross}

    def plan(fid: str, k: int) -> list[EditChain]:
        if fid == "A":
            return [c_a]
        if same_call:
            return [c_cross, c_clear]
        return [c_clear] if k == 0 else [c_cross]

    return ScriptedSim(noms, table), plan, (c_clear, c_cross)


def test_h3_beam_does_not_pick_crossing_to_save_fuel(monkeypatch) -> None:
    sim, plan, (c_clear, _c_cross) = _crossing_sim(5.0, same_call=True)
    _patch_candidates(monkeypatch, plan)
    cfg = SequencerConfig(cps=0, disable_prescreen=True, run_1opt=False)
    sol = solve_wave(_wave("A", "B"), ENV, sim, config=cfg)  # type: ignore[arg-type]
    assert sol.feasible, sol.feasibility.reasons
    assert sol.chains["B"] == c_clear
    assert count_coaltitude_crossings(list(sol.trajectories.values()), 1000.0, 4.5) == 0


@pytest.mark.parametrize(("save_kg", "accepted"), [(5.0, False), (100.0, True)])
def test_h3_one_opt_uses_true_objective(monkeypatch, save_kg: float, accepted: bool) -> None:
    sim, plan, (c_clear, c_cross) = _crossing_sim(save_kg, same_call=False)
    _patch_candidates(monkeypatch, plan)
    cfg = SequencerConfig(cps=0, disable_prescreen=True, run_1opt=True, n_1opt_flights=2)
    sol = solve_wave(_wave("A", "B"), ENV, sim, config=cfg)  # type: ignore[arg-type]
    assert sol.feasible, sol.feasibility.reasons
    assert sol.chains["B"] == (c_cross if accepted else c_clear)
    base = _crossing_sim(0.0, same_call=False)[0].table[("B", c_clear)]
    # whichever is returned, J_ops must never exceed the pre-1-opt objective
    nom_t = {"A": 1000.0, "B": 1050.0}
    from mountaincarve.env import wave_ops_cost

    start = wave_ops_cost({"A": sol.trajectories["A"], "B": base}, nom_t, ENV)
    assert sol.j_ops <= start + 1e-6


# --------------------------------------------------------------------------------------
# M02: keep a viable alternative for the successor
# --------------------------------------------------------------------------------------


def test_m02_keeps_alternative_that_leaves_successor_reachable(monkeypatch) -> None:
    a_early, a_late, c_b = _chain(1), _chain(2), _chain(3)
    tr_ae = _scripted_traj("A", PATH_A, 1000.0, 5000.0, 300.0)  # dearer ...
    tr_al = _scripted_traj("A", PATH_A, 1100.0, 5000.0, 50.0)  # ... cheaper, but B unreachable
    tr_b = _scripted_traj("B", PATH_B, 1090.0, 3000.0, 100.0)
    noms = {
        "A": _info("A", tr_ae, 1000.0, 800.0, 1400.0),
        "B": _info("B", tr_b, 1050.0, 700.0, 1090.0),  # B must land by 1090 s
    }
    table = {("A", a_early): tr_ae, ("A", a_late): tr_al, ("B", c_b): tr_b}
    sim = ScriptedSim(noms, table)
    _patch_candidates(monkeypatch, lambda fid, k: [a_late, a_early] if fid == "A" else [c_b])
    cfg = SequencerConfig(cps=0, disable_prescreen=True, run_1opt=False, beam_width=2)
    sol = solve_wave(_wave("A", "B"), ENV, sim, config=cfg)  # type: ignore[arg-type]
    assert sol.feasible, sol.feasibility.reasons
    assert sol.chains["A"] == a_early

    one = SequencerConfig(cps=0, disable_prescreen=True, run_1opt=False, n_alternatives=1)
    _patch_candidates(monkeypatch, lambda fid, k: [a_late, a_early] if fid == "A" else [c_b])
    assert not solve_wave(_wave("A", "B"), ENV, sim, config=one).feasible  # type: ignore[arg-type]


# --------------------------------------------------------------------------------------
# End to end with the kinematic fake, and with the real simulator
# --------------------------------------------------------------------------------------


def _check_invariants(sol, cfg: SequencerConfig, fcfs: list[str]) -> None:
    order = sorted(sol.trajectories, key=lambda f: sol.trajectories[f].faf_time_s)
    assert list(sol.sequence_order) == order
    if sol.feasible:
        assert _rank_ok(sol, fcfs, cfg.cps)
        for a, b in zip(order, order[1:], strict=False):
            gap = sol.trajectories[b].faf_time_s - sol.trajectories[a].faf_time_s
            assert gap >= SEP_MM - 1e-6


def test_kinematic_wave_realized_order_invariants() -> None:
    wave = ArrivalWave(
        "k",
        (
            _flight("F1", -30.0, 20.0, 0.0),
            _flight("F2", -30.0, 22.0, 60.0),
            _flight("F3", -28.0, 18.0, 170.0),
            _flight("F4", -32.0, 24.0, 240.0),
        ),
        wind=NO_WIND,
    )
    sim = KinematicSim(ENV)
    cfg = SequencerConfig(cps=1, beam_width=2, n_candidates=24, top_k=4)
    sol = solve_wave(wave, ENV, sim, config=cfg)  # type: ignore[arg-type]
    noms = sim.get_wave_nominals(wave)
    fcfs = sorted(noms, key=lambda f: (noms[f].t_nom_s, f))
    assert sol.feasible, sol.feasibility.reasons
    _check_invariants(sol, cfg, fcfs)


@pytest.mark.strangetide
def test_real_simulator_realized_order_invariants() -> None:
    env = make_kdfw_18r_env()
    wave = ArrivalWave(
        "real",
        (
            ArrivalFlight("NW", "E", 0.0, -30.0, 22.0, 11_000.0, 260.0),
            ArrivalFlight("SW", "E", 0.0, 5.0, -25.0, 11_000.0, 260.0),
            ArrivalFlight("NW2", "E", 30.0, -32.0, 24.0, 11_000.0, 260.0),
        ),
        wind=NO_WIND,
    )
    sim = StrangetideSimulator(env)
    cfg = SequencerConfig(cps=2, beam_width=2, n_candidates=24, top_k=5, eta_tol_s=35.0)
    sol = solve_wave(wave, env, sim, config=cfg)
    noms = sim.get_wave_nominals(wave)
    fcfs = sorted(noms, key=lambda f: (noms[f].t_nom_s, f))
    if sol.trajectories:
        _check_invariants(sol, cfg, fcfs)
