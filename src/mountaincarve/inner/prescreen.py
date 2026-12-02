"""Stage 1 fast kinematic pre-screen and filter calibration (plan §3.3, §6 M0).

Analytically evaluates candidate ``EditChain``s in microseconds: path length,
approximate FAF ETA, keep-out polygon check, and exact grid-weight integral
``<w, drho>``. Discards keep-out violations and candidates whose approximate
ETA misses ``t_slot`` by more than ``eta_tol_s``.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, field

import numpy as np
from numpy.typing import NDArray

from mountaincarve.env import (
    FAF_SPACING_TOL_S,
    ArrivalFlight,
    TmaEnvironment,
    Trajectory4D,
    WakeClass,
    WindSpec,
    check_trajectory_against_scheduled,
    env_runway_spec,
    env_same_runway,
    flight_ops_cost,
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
    geom: EditGeometry, entry_alt_ft: float, target_faf_alt_ft: float,
    profile: NominalProfile | None = None,
) -> NDArray[np.float64]:
    xy = geom.polyline_xy
    if len(xy) < 2:
        return np.array([[xy[0, 0], xy[0, 1], entry_alt_ft]], dtype=float)
    seg = np.diff(xy, axis=0)
    cum = np.r_[0.0, np.cumsum(np.hypot(seg[:, 0], seg[:, 1]))]
    total = max(cum[-1], 1e-6)
    if profile is not None:
        # A single long TF can span level flight and the entire descent. Evaluate
        # altitude inside it before integrating occupancy or testing a keep-out.
        stations = np.union1d(cum, np.arange(0.0, total, 0.25))
        xy = np.column_stack([np.interp(stations, cum, xy[:, axis]) for axis in (0, 1)])
        z = np.interp(total - stations, profile.d_nm, profile.z_ft)
    else:
        z = entry_alt_ft + (cum / total) * (target_faf_alt_ft - entry_alt_ft)
    return np.column_stack([xy[:, 0], xy[:, 1], z])


FLOOR_MARGIN_S = 12.0  # estimate-error allowance on the hard-floor early cut
CORNER_FACTOR = 0.996  # flown length / sharp-polyline length (fly-by rounding, measured ~0.99)
_MIN_PROFILE_SAMPLES = 8


@dataclass(frozen=True)
class NominalProfile:
    """Time-to-go versus distance-to-go along the flight's simulated nominal rollout."""

    d_nm: NDArray[np.float64]  # distance to the FAF, ascending
    ttg_s: NDArray[np.float64]  # time to the FAF, ascending with ``d_nm``
    gs_far_nm_s: float  # ground speed over the farthest ~8 NM (used to extrapolate)

    z_ft: NDArray[np.float64]

    def time_to_go_s(self, dist_nm: float) -> float:
        if dist_nm <= self.d_nm[-1]:
            return float(np.interp(dist_nm, self.d_nm, self.ttg_s))
        return float(self.ttg_s[-1] + (dist_nm - self.d_nm[-1]) / self.gs_far_nm_s)


def nominal_profile(nom_info: NominalFlightInfo) -> NominalProfile | None:
    """Build the time-to-go profile from the cached nominal trajectory (None if unusable)."""
    tr = nom_info.nominal_traj
    if not math.isfinite(nom_info.t_nom_s) or not tr.strangetide_feasible or len(tr.t_s) < _MIN_PROFILE_SAMPLES:
        return None
    seg = np.hypot(np.diff(tr.xyz[:, 0]), np.diff(tr.xyz[:, 1]))
    d = float(np.sum(seg)) - np.r_[0.0, np.cumsum(seg)]
    ttg = tr.t_s[-1] - tr.t_s
    d, ttg = d[::-1], ttg[::-1]  # ascending distance
    keep = np.r_[True, np.diff(d) > 1e-9]
    d, ttg = d[keep], ttg[keep]
    if len(d) < 2 or d[-1] < 5.0 or ttg[-1] <= 0.0:
        return None
    far = d > d[-1] - 8.0
    span_t = float(ttg[far].max() - ttg[far].min())
    span_d = float(d[far].max() - d[far].min())
    gs_far = span_d / span_t if span_t > 1.0 and span_d > 0.5 else d[-1] / ttg[-1]
    return NominalProfile(d_nm=d, ttg_s=ttg, gs_far_nm_s=max(0.04, gs_far), z_ft=tr.xyz[::-1, 2][keep])


def estimate_faf_time_s(
    flight: ArrivalFlight,
    geom: EditGeometry,
    nom_info: NominalFlightInfo,
    nom_length_nm: float,
    profile: NominalProfile | None = None,
) -> float:
    """Fast analytical FAF ETA estimate from the flight's nominal time-to-go profile.

    Speed and altitude schedules in the rollout are functions of distance to go, so extra
    path inserted by an edit is flown at the nominal's upstream ground speed while the
    approach part (last ~10 NM) keeps the nominal timing. ``Speed`` edits are ignored:
    in the rollout a CAS edit moves the FAF time by only a few seconds.
    ``nom_length_nm`` is only used by the constant-speed fallback (unusable nominal).
    """
    prof = profile if profile is not None else nominal_profile(nom_info)
    length = geom.total_length_nm * CORNER_FACTOR
    if prof is not None:
        base_time = prof.time_to_go_s(length)
        if nom_info.timing_samples:
            # Interpolate the duration residual separately at each measured CAS.
            # On a short route the nominal can descend immediately, whereas a
            # longer route at the same CAS includes a level segment and deceleration.
            by_cas = {}
            for cas, dist, transit in nom_info.timing_samples:
                by_cas.setdefault(cas, []).append((dist, transit - prof.time_to_go_s(dist)))
            speeds = sorted(by_cas)
            residuals = []
            for cas in speeds:
                dist, residual = zip(*sorted(by_cas[cas]), strict=True)
                residuals.append(np.interp(length, dist, residual))
            base_time += float(np.interp(geom.target_cas_kt, speeds, residuals))
        return flight.entry_time_s + base_time
    nom_dur = max(60.0, nom_info.t_nom_s - flight.entry_time_s)
    return flight.entry_time_s + length / max(0.04, nom_length_nm / nom_dur)


def prescreen_candidates(
    flight: ArrivalFlight,
    chains: Sequence[EditChain],
    nom_info: NominalFlightInfo,
    t_slot_s: float,
    env: TmaEnvironment,
    weights: NDArray[np.float64] | None = None,
    *,
    eta_tol_s: float = 25.0,
    structural_cost_scale: float = 1.0,
    t_floor_s: float | None = None,
    allow_earlier_than_slot: bool | None = None,
) -> tuple[list[PrescreenResult], list[PrescreenResult]]:
    """Run Stage 1 pre-screen on ``chains``; returns ``(survivors_sorted, rejected)``.

    ``t_slot_s`` is the ranking target. ``t_floor_s`` is the hard separation floor: a
    candidate is rejected early only when its estimate is below the floor by more than
    ``FLOOR_MARGIN_S``; arriving before ``t_slot_s`` but after the floor is never
    penalized. ``t_floor_s=None`` means no floor, hence no early-side cut. The late-side
    cut (``eta_err > eta_tol_s``) always applies. ``allow_earlier_than_slot`` is a
    deprecated alias: ``True`` = no floor, ``False`` = ``t_floor_s = t_slot_s``.
    """
    if t_floor_s is None and allow_earlier_than_slot is not None:
        t_floor_s = None if allow_earlier_than_slot else t_slot_s
    rwy = env_runway_spec(env, flight.runway)
    nom_geom = build_edit_geometry(flight, EditChain(), rwy.faf_gate, runway=rwy)
    nom_len = max(1.0, nom_geom.total_length_nm)
    profile = nominal_profile(nom_info)
    target_faf_alt = 0.5 * (rwy.faf_gate.alt_min_ft + rwy.faf_gate.alt_max_ft)
    cw = env.cost_weights
    has_weights = weights is not None and bool(np.any(weights > 0.0))

    survivors: list[PrescreenResult] = []
    rejected: list[PrescreenResult] = []

    for ch in chains:
        geom = build_edit_geometry(flight, ch, rwy.faf_gate, runway=rwy)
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

        xyz = _analytic_xyz(geom, flight.entry_alt_ft, target_faf_alt, profile)
        kz_hit = any(kz.violated_by(xyz) for kz in env.keep_outs)
        est_t = estimate_faf_time_s(flight, geom, nom_info, nom_len, profile)
        eta_err = est_t - t_slot_s

        # Approximate fuel proportional to path length + nominal fuel
        est_fuel = max(20.0, nom_info.nominal_traj.fuel_kg) * (geom.total_length_nm / nom_len)
        est_delay = max(0.0, est_t - nom_info.t_nom_s)
        est_ops = cw.w_fuel * est_fuel + cw.w_delay * est_delay + cw.w_tok * (ch.n_tactical + structural_cost_scale * ch.n_structural)

        grid_cost = float(np.vdot(weights, env.grid.occupancy(xyz))) if has_weights else 0.0
        # Earlier than the slot is fine (less delay); only lateness is penalized for ranking
        score = est_ops + grid_cost + 0.35 * max(0.0, eta_err)

        passed = True
        reason = ""
        if kz_hit:
            passed = False
            reason = "keep-out polygon"
        elif t_floor_s is not None and est_t < t_floor_s - FLOOR_MARGIN_S:
            passed = False
            reason = f"early: est {est_t - t_floor_s:+.1f}s vs floor"
        elif eta_err > eta_tol_s:
            passed = False
            reason = f"late: eta_err={eta_err:+.1f}s > +{eta_tol_s:.1f}s"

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
    # Truly feasible candidates rejected by Stage 1, by reason: keep-out/early/late/invalid.
    false_rejections_by_reason: dict[str, int] = field(default_factory=dict)
    # Whether the lowest-real-cost truly feasible candidate passed Stage 1 / is in the top-K.
    # ``None`` when no candidate is truly feasible.
    best_feasible_survived: bool | None = None
    best_feasible_in_topk: bool | None = None
    mean_eta_signed_err_s: float = math.nan  # mean of (estimate - simulated), s
    floor_s: float = math.nan  # separation floor used (nan = none)


def floor_from_scheduled(
    scheduled: Sequence[tuple[Trajectory4D, WakeClass]],
    wake: WakeClass,
    t_slot_s: float,
    env: TmaEnvironment,
    *,
    runway: str = "",
) -> float | None:
    """Hard FAF floor: latest same-runway leader at or before the slot plus wake time sep."""
    floors = [
        tr.faf_time_s + env.time_sep(w, wake)
        for tr, w in scheduled
        if math.isfinite(tr.faf_time_s)
        and tr.faf_time_s <= t_slot_s
        and env_same_runway(env, tr.runway, runway)
    ]
    return max(floors) if floors else None


def _reject_category(r: PrescreenResult) -> str:
    if not r.geom.valid:
        return "invalid"
    if r.keepout_hit:
        return "keep-out"
    return "early" if r.reject_reason.startswith("early") else "late"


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
    t_floor_s: float | None = None,
) -> PrescreenCalibration:
    """Verify every candidate in Strangetide to measure Stage 1 false-rejection rate.

    Uses the production Stage 1 call (same ``eta_tol_s``/floor). When ``t_floor_s`` is
    ``None`` the floor is derived from ``scheduled`` leaders (``floor_from_scheduled``).
    "Truly feasible" = passes ``check_trajectory_against_scheduled`` and arrives no earlier
    than the same floor (minus the separation tolerance).
    """
    if t_floor_s is None:
        t_floor_s = floor_from_scheduled(
            scheduled, flight.wake, t_slot_s, env, runway=flight.runway
        )
    survivors, rejected = prescreen_candidates(
        flight, chains, nom_info, t_slot_s, env, weights, eta_tol_s=eta_tol_s, t_floor_s=t_floor_s
    )
    ordered = survivors + rejected
    n_surv = len(survivors)
    has_w = weights is not None and bool(np.any(weights > 0.0))

    trajs = sim.simulate_chains_batch(flight, [r.chain for r in ordered], wind)
    n_true_feas = n_feas_surv = n_feas_topk = 0
    eta_errs: list[float] = []
    signed: list[float] = []
    by_reason: dict[str, int] = {}
    best_idx: int | None = None
    best_cost = math.inf

    for idx, (tr, res) in enumerate(zip(trajs, ordered, strict=True)):
        if tr.strangetide_feasible and math.isfinite(res.est_faf_time_s):
            eta_errs.append(abs(tr.faf_time_s - res.est_faf_time_s))
            signed.append(res.est_faf_time_s - tr.faf_time_s)
        ok, _ = check_trajectory_against_scheduled(tr, flight.wake, scheduled, env)
        if ok and t_floor_s is not None and tr.faf_time_s < t_floor_s - FAF_SPACING_TOL_S:
            ok = False
        if not ok:
            continue
        n_true_feas += 1
        cost = flight_ops_cost(tr, nom_info.t_nom_s, env.cost_weights)
        if has_w and weights is not None:
            cost += float(np.vdot(weights, env.grid.occupancy(tr.xyz)))
        if cost < best_cost:
            best_cost, best_idx = cost, idx
        if idx < n_surv:
            n_feas_surv += 1
            if idx < top_k:
                n_feas_topk += 1
        else:
            cat = _reject_category(res)
            by_reason[cat] = by_reason.get(cat, 0) + 1

    frr = 0.0 if n_true_feas == 0 else (n_true_feas - n_feas_surv) / n_true_feas
    return PrescreenCalibration(
        n_total=len(ordered),
        n_prescreen_passed=n_surv,
        n_true_feasible=n_true_feas,
        n_feasible_in_prescreen=n_feas_surv,
        n_feasible_in_topk=n_feas_topk,
        false_rejection_rate=float(frr),
        topk_miss=(n_true_feas > 0 and n_feas_topk == 0),
        mean_eta_abs_err_s=float(np.mean(eta_errs)) if eta_errs else math.nan,
        false_rejections_by_reason=by_reason,
        best_feasible_survived=None if best_idx is None else best_idx < n_surv,
        best_feasible_in_topk=None if best_idx is None else best_idx < min(n_surv, top_k),
        mean_eta_signed_err_s=float(np.mean(signed)) if signed else math.nan,
        floor_s=math.nan if t_floor_s is None else float(t_floor_s),
    )
