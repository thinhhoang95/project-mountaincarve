"""Stage 1 fast kinematic pre-screen and filter calibration (plan §3.3, §6 M0).

Analytically evaluates candidate ``EditChain``s in microseconds: path length,
approximate FAF ETA, keep-out polygon check, and exact grid-weight integral
``<w, drho>``. Discards keep-out violations and candidates whose approximate
ETA misses ``t_slot`` by more than ``eta_tol_s``.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

from mountaincarve.env import (
    ArrivalFlight,
    TmaEnvironment,
    Trajectory4D,
    WakeClass,
    WindSpec,
    check_keep_outs,
    check_trajectory_against_scheduled,
)
from mountaincarve.inner.grammar import EditChain
from mountaincarve.inner.simulator import (
    EditGeometry,
    NominalFlightInfo,
    StrangetideSimulator,
    build_edit_geometry,
)


@dataclass(frozen=True)
class PrescreenResult:
    """Analytical Stage 1 score for one candidate ``EditChain``."""

    chain: EditChain
    geom: EditGeometry
    est_faf_time_s: float
    eta_err_s: float
    grid_cost: float
    est_ops_cost: float
    score: float
    keepout_hit: bool
    passed: bool
    reject_reason: str = ""


def _analytic_xyz(
    geom: EditGeometry, entry_alt_ft: float, target_faf_alt_ft: float
) -> NDArray[np.float64]:
    xy = geom.polyline_xy
    if len(xy) < 2:
        return np.array([[xy[0, 0], xy[0, 1], entry_alt_ft]], dtype=float)
    seg = np.diff(xy, axis=0)
    cum = np.r_[0.0, np.cumsum(np.hypot(seg[:, 0], seg[:, 1]))]
    total = max(cum[-1], 1e-6)
    frac = cum / total
    z = entry_alt_ft + frac * (target_faf_alt_ft - entry_alt_ft)
    return np.column_stack([xy[:, 0], xy[:, 1], z])


def estimate_faf_time_s(
    flight: ArrivalFlight,
    geom: EditGeometry,
    nom_info: NominalFlightInfo,
    nom_length_nm: float,
) -> float:
    """Fast analytical FAF ETA estimate calibrated to the flight's nominal rollout."""
    nom_dur = max(60.0, nom_info.t_nom_s - flight.entry_time_s)
    nom_gs_nm_s = max(0.04, nom_length_nm / nom_dur)
    # Speed edits affect the upper descent segment (~30% sensitivity due to fixed approach decel)
    cas_ratio = geom.target_cas_kt / max(150.0, flight.entry_cas_kt)
    eff_gs_nm_s = nom_gs_nm_s * (0.70 + 0.30 * cas_ratio)
    # Account for fly-by turn rounding on multi-waypoint edits (~3% shorter than sharp polyline)
    corner_factor = 0.965 if len(geom.nodes) > 4 else 1.0
    return flight.entry_time_s + (geom.total_length_nm * corner_factor) / max(0.035, eff_gs_nm_s)


def prescreen_candidates(
    flight: ArrivalFlight,
    chains: Sequence[EditChain],
    nom_info: NominalFlightInfo,
    t_slot_s: float,
    env: TmaEnvironment,
    weights: NDArray[np.float64] | None = None,
    *,
    eta_tol_s: float = 25.0,
    allow_earlier_than_slot: bool = False,
) -> tuple[list[PrescreenResult], list[PrescreenResult]]:
    """Run Stage 1 pre-screen on ``chains``; returns ``(survivors_sorted, rejected)``."""
    nom_geom = build_edit_geometry(flight, EditChain(), env.faf_gate)
    nom_len = max(1.0, nom_geom.total_length_nm)
    target_faf_alt = 0.5 * (env.faf_gate.alt_min_ft + env.faf_gate.alt_max_ft)
    cw = env.cost_weights
    has_weights = weights is not None and bool(np.any(weights > 0.0))

    survivors: list[PrescreenResult] = []
    rejected: list[PrescreenResult] = []

    for ch in chains:
        geom = build_edit_geometry(flight, ch, env.faf_gate)
        if not geom.valid:
            rejected.append(
                PrescreenResult(
                    chain=ch,
                    geom=geom,
                    est_faf_time_s=math.inf,
                    eta_err_s=math.inf,
                    grid_cost=math.inf,
                    est_ops_cost=math.inf,
                    score=math.inf,
                    keepout_hit=False,
                    passed=False,
                    reject_reason=geom.invalid_reason,
                )
            )
            continue

        xyz = _analytic_xyz(geom, flight.entry_alt_ft, target_faf_alt)
        kz_hit = any(kz.violated_by(xyz) for kz in env.keep_outs)
        est_t = estimate_faf_time_s(flight, geom, nom_info, nom_len)
        eta_err = est_t - t_slot_s

        # Approximate fuel proportional to path length + nominal fuel
        est_fuel = max(20.0, nom_info.nominal_traj.fuel_kg) * (geom.total_length_nm / nom_len)
        est_delay = max(0.0, est_t - nom_info.t_nom_s)
        est_ops = cw.w_fuel * est_fuel + cw.w_delay * est_delay + cw.w_tok * ch.n_tokens

        grid_cost = float(np.vdot(weights, env.grid.occupancy(xyz))) if has_weights else 0.0
        # Penalize arriving earlier than a hard separation slot much more than slightly late
        early_pen = 6.0 * max(0.0, -eta_err) if not allow_earlier_than_slot else 0.0
        score = est_ops + grid_cost + early_pen + 0.35 * max(0.0, eta_err)

        passed = True
        reason = ""
        early_tol = eta_tol_s if allow_earlier_than_slot else min(12.0, eta_tol_s * 0.5)
        if kz_hit:
            passed = False
            reason = "keep-out polygon"
        elif (eta_err < -early_tol) or (eta_err > eta_tol_s):
            passed = False
            reason = f"eta_err={eta_err:+.1f}s outside [-{early_tol:.1f}, +{eta_tol_s:.1f}]s"

        res = PrescreenResult(
            chain=ch,
            geom=geom,
            est_faf_time_s=est_t,
            eta_err_s=eta_err,
            grid_cost=grid_cost,
            est_ops_cost=est_ops,
            score=score,
            keepout_hit=kz_hit,
            passed=passed,
            reject_reason=reason,
        )
        if passed:
            survivors.append(res)
        else:
            rejected.append(res)

    survivors.sort(key=lambda r: r.score)
    rejected.sort(key=lambda r: abs(r.eta_err_s) if math.isfinite(r.eta_err_s) else 1e9)
    return survivors, rejected


@dataclass(frozen=True)
class PrescreenCalibration:
    """Result of full-candidate Strangetide calibration (plan §3.3, §6 M0)."""

    n_total: int
    n_prescreen_passed: int
    n_true_feasible: int
    n_feasible_in_prescreen: int
    n_feasible_in_topk: int
    false_rejection_rate: float  # fraction of true-feasible candidates rejected by Stage 1
    topk_miss: bool  # True if feasible candidates existed but none were in Stage 1 top-K
    mean_eta_abs_err_s: float


def calibrate_prescreen(
    flight: ArrivalFlight,
    chains: Sequence[EditChain],
    nom_info: NominalFlightInfo,
    t_slot_s: float,
    scheduled: Sequence[tuple[Trajectory4D, WakeClass]],
    wind: WindSpec,
    env: TmaEnvironment,
    sim: StrangetideSimulator,
    weights: NDArray[np.float64] | None = None,
    *,
    eta_tol_s: float = 25.0,
    top_k: int = 6,
) -> PrescreenCalibration:
    """Verify every candidate in Strangetide to measure Stage 1 false-rejection rate."""
    survivors, rejected = prescreen_candidates(
        flight, chains, nom_info, t_slot_s, env, weights, eta_tol_s=eta_tol_s
    )
    all_ordered = [r.chain for r in survivors] + [r.chain for r in rejected]
    est_times = [r.est_faf_time_s for r in survivors] + [r.est_faf_time_s for r in rejected]
    n_surv = len(survivors)

    trajs = sim.simulate_chains_batch(flight, all_ordered, wind)
    n_true_feas = 0
    n_feas_surv = 0
    n_feas_topk = 0
    eta_errs: list[float] = []

    for idx, (tr, est_t) in enumerate(zip(trajs, est_times, strict=True)):
        if tr.strangetide_feasible and math.isfinite(est_t):
            eta_errs.append(abs(tr.faf_time_s - est_t))
        ok, _ = check_trajectory_against_scheduled(tr, flight.wake, scheduled, env)
        if ok:
            n_true_feas += 1
            if idx < n_surv:
                n_feas_surv += 1
            if idx < min(n_surv, top_k):
                n_feas_topk += 1

    frr = 0.0 if n_true_feas == 0 else (n_true_feas - n_feas_surv) / n_true_feas
    return PrescreenCalibration(
        n_total=len(all_ordered),
        n_prescreen_passed=n_surv,
        n_true_feasible=n_true_feas,
        n_feasible_in_prescreen=n_feas_surv,
        n_feasible_in_topk=n_feas_topk,
        false_rejection_rate=float(frr),
        topk_miss=(n_true_feas > 0 and n_feas_topk == 0),
        mean_eta_abs_err_s=float(np.mean(eta_errs)) if eta_errs else math.nan,
    )
