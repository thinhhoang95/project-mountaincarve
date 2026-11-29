"""TMA environment, hard wave feasibility checker, and soft operational cost (plan §3.2, §6 M0).

Separates hard feasibility (mandatory acceptance gate) from soft operational
costs ``J_ops`` and enforces separate reporting of incomplete/infeasible waves
and off-chart interventions.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Literal

import numpy as np
from numpy.typing import NDArray

from mountaincarve.frame import FafFrame
from mountaincarve.grid import Grid3D

WakeClass = Literal["L", "M", "H"]

# Wake-dependent leader->follower FAF time separation (s), prototype values
# aligned with typical runway/radar wake spacing at ~160-175 kt approach speed.
DEFAULT_WAKE_TIME_SEP_S: dict[tuple[WakeClass, WakeClass], float] = {
    ("L", "L"): 80.0,
    ("L", "M"): 80.0,
    ("L", "H"): 80.0,
    ("M", "L"): 110.0,
    ("M", "M"): 85.0,
    ("M", "H"): 85.0,
    ("H", "L"): 150.0,
    ("H", "M"): 120.0,
    ("H", "H"): 95.0,
}

# Wake-dependent 4D horizontal radar separation minima (NM)
DEFAULT_WAKE_HORIZ_SEP_NM: dict[tuple[WakeClass, WakeClass], float] = {
    ("L", "L"): 3.0,
    ("L", "M"): 3.0,
    ("L", "H"): 3.0,
    ("M", "L"): 4.0,
    ("M", "M"): 3.0,
    ("M", "H"): 3.0,
    ("H", "L"): 6.0,
    ("H", "M"): 5.0,
    ("H", "H"): 4.0,
}

DEFAULT_VERTICAL_SEP_FT = 1_000.0


@dataclass(frozen=True)
class KeepOutZone:
    """Departure keep-out polygon in the FAF frame (NM) with vertical bounds (ft MSL)."""

    name: str
    polygon_nm: tuple[tuple[float, float], ...]  # closed or open vertex ring (x_nm, y_nm)
    z_min_ft: float = 0.0
    z_max_ft: float = 20_000.0

    def __post_init__(self) -> None:
        if len(self.polygon_nm) < 3:
            raise ValueError("KeepOutZone polygon must have at least 3 vertices")
        if self.z_min_ft >= self.z_max_ft:
            raise ValueError("z_min_ft must be < z_max_ft")

    def contains_points(
        self, x_nm: NDArray[np.float64], y_nm: NDArray[np.float64], z_ft: NDArray[np.float64]
    ) -> NDArray[np.bool_]:
        """Vectorized ray-casting point-in-polygon check with altitude band test."""
        in_z = (z_ft >= self.z_min_ft) & (z_ft <= self.z_max_ft)
        if not np.any(in_z):
            return np.zeros_like(in_z, dtype=bool)
        inside = np.zeros(x_nm.shape, dtype=bool)
        xs = x_nm[in_z]
        ys = y_nm[in_z]
        poly = self.polygon_nm
        n = len(poly)
        hit = np.zeros(xs.shape, dtype=bool)
        for i in range(n):
            x1, y1 = poly[i]
            x2, y2 = poly[(i + 1) % n]
            cond = (y1 > ys) != (y2 > ys)
            # Avoid divide-by-zero when y1 == y2 (cond is False there anyway)
            denom = (y2 - y1) if y2 != y1 else 1.0
            x_int = x1 + (ys - y1) * (x2 - x1) / denom
            hit ^= cond & (xs < x_int)
        inside[in_z] = hit
        return inside

    def violated_by(self, xyz: NDArray[np.float64]) -> bool:
        """Return True if any sample or midpoint of ``xyz`` (n, 3) lies inside the zone."""
        if len(xyz) == 0:
            return False
        if np.any(self.contains_points(xyz[:, 0], xyz[:, 1], xyz[:, 2])):
            return True
        if len(xyz) >= 2:
            mids = 0.5 * (xyz[:-1] + xyz[1:])
            if np.any(self.contains_points(mids[:, 0], mids[:, 1], mids[:, 2])):
                return True
        return False


@dataclass(frozen=True)
class FafGate:
    """Mandatory FAF stabilization gate (plan §3.1, §3.2)."""

    alt_min_ft: float = 2_500.0
    alt_max_ft: float = 3_500.0
    cas_min_kt: float = 150.0
    cas_max_kt: float = 205.0
    min_stabilized_nm: float = 4.0
    final_xtrack_tol_nm: float = 0.5
    final_heading_tol_deg: float = 15.0
    faf_capture_radius_nm: float = 0.75


@dataclass(frozen=True)
class OpsCostWeights:
    """Weights for the soft operational cost ``J_ops`` (plan §3.2)."""

    w_fuel: float = 1.0  # per kg fuel
    w_delay: float = 1.5  # per s delay
    w_tok: float = 15.0  # per edit token (information bottleneck)
    w_cross: float = 40.0  # per co-altitude crossing (< 1,000 ft vertical sep)


@dataclass(frozen=True)
class WindSpec:
    """Simple wind vector (from-direction deg true, speed kt) applied uniformly or by layer."""

    from_deg: float = 270.0
    speed_kt: float = 10.0
    upper_from_deg: float | None = None
    upper_speed_kt: float | None = None
    upper_alt_ft: float = 18_000.0


@dataclass(frozen=True)
class ArrivalFlight:
    """Single arrival aircraft in a wave."""

    flight_id: str
    entry_fix: str
    entry_time_s: float  # wave-relative entry time (s)
    entry_x_nm: float
    entry_y_nm: float
    entry_alt_ft: float
    entry_cas_kt: float
    wake: WakeClass = "M"
    aircraft_type: str = "synthetic"  # strangetide aircraft identifier
    entry_heading_deg: float | None = None  # true heading; None = pointed toward FAF


@dataclass(frozen=True)
class ArrivalWave:
    """A stochastic or ADS-B-derived arrival wave."""

    wave_id: str
    flights: tuple[ArrivalFlight, ...]
    wind: WindSpec = field(default_factory=WindSpec)
    kind: str = "nominal"  # e.g. "nominal", "burst", "calibration"
    source_meta: dict[str, str | float | int] = field(default_factory=dict)

    def flight_by_id(self, flight_id: str) -> ArrivalFlight:
        for f in self.flights:
            if f.flight_id == flight_id:
                return f
        raise KeyError(flight_id)


@dataclass(frozen=True)
class Trajectory4D:
    """Simulated 4D trajectory in the FAF frame."""

    flight_id: str
    t_s: NDArray[np.float64]  # wave-relative time (s), strictly increasing
    xyz: NDArray[np.float64]  # shape (n, 3): x_nm, y_nm, z_ft
    cas_kt: NDArray[np.float64]
    fuel_kg: float
    faf_time_s: float
    n_tokens: int
    strangetide_feasible: bool = True
    reached_gate: bool = True
    all_met: bool = True
    status_detail: str = ""
    off_chart: bool = False  # True if an off-chart tactical fallback was used

    @property
    def n_samples(self) -> int:
        return len(self.t_s)


@dataclass(frozen=True)
class TmaEnvironment:
    """Shared TMA geometry, grid, keep-outs, gate, and separation rules."""

    name: str
    frame: FafFrame
    grid: Grid3D
    faf_gate: FafGate = field(default_factory=FafGate)
    keep_outs: tuple[KeepOutZone, ...] = ()
    cost_weights: OpsCostWeights = field(default_factory=OpsCostWeights)
    vertical_sep_ft: float = DEFAULT_VERTICAL_SEP_FT
    wake_time_sep_s: Mapping[tuple[WakeClass, WakeClass], float] = field(
        default_factory=lambda: dict(DEFAULT_WAKE_TIME_SEP_S)
    )
    wake_horiz_sep_nm: Mapping[tuple[WakeClass, WakeClass], float] = field(
        default_factory=lambda: dict(DEFAULT_WAKE_HORIZ_SEP_NM)
    )

    def time_sep(self, leader: WakeClass, follower: WakeClass) -> float:
        return float(self.wake_time_sep_s[(leader, follower)])

    def horiz_sep(self, leader: WakeClass, follower: WakeClass) -> float:
        return float(self.wake_horiz_sep_nm[(leader, follower)])


@dataclass(frozen=True)
class FeasibilityReport:
    """Result of the hard wave acceptance rule (plan §3.2)."""

    feasible: bool
    reasons: tuple[str, ...] = ()
    missing_flights: tuple[str, ...] = ()
    sim_failures: tuple[str, ...] = ()
    gate_failures: tuple[str, ...] = ()
    keepout_violations: tuple[str, ...] = ()
    separation_conflicts: tuple[tuple[str, str, float, float], ...] = ()  # (a, b, min_h_nm, min_v_ft)
    n_off_chart: int = 0


def check_faf_gate(traj: Trajectory4D, gate: FafGate) -> list[str]:
    """Verify FAF altitude/speed gate and stabilized final segment."""
    errs: list[str] = []
    if traj.n_samples < 2:
        return ["trajectory has fewer than 2 samples"]
    end_x, end_y, end_z = traj.xyz[-1]
    dist_faf = math.hypot(end_x, end_y)
    if dist_faf > gate.faf_capture_radius_nm:
        errs.append(f"end point {dist_faf:.2f} NM from FAF (> {gate.faf_capture_radius_nm} NM)")
    if not (gate.alt_min_ft <= end_z <= gate.alt_max_ft):
        errs.append(f"FAF alt {end_z:.0f} ft outside [{gate.alt_min_ft:.0f}, {gate.alt_max_ft:.0f}]")
    end_cas = float(traj.cas_kt[-1])
    if not (gate.cas_min_kt <= end_cas <= gate.cas_max_kt):
        errs.append(f"FAF CAS {end_cas:.1f} kt outside [{gate.cas_min_kt:.0f}, {gate.cas_max_kt:.0f}]")

    # Stabilized final check: points within [-min_stabilized_nm, 0] along x near end of trajectory
    # Walk backwards from the end until x <= -min_stabilized_nm.
    stab_ok = False
    for idx in range(traj.n_samples - 1, -1, -1):
        x, y = float(traj.xyz[idx, 0]), float(traj.xyz[idx, 1])
        if abs(y) > gate.final_xtrack_tol_nm:
            # Must stay within xtrack tolerance for at least min_stabilized_nm before FAF
            if idx < traj.n_samples - 1:
                covered = float(traj.xyz[-1, 0] - traj.xyz[idx + 1, 0])
                stab_ok = covered >= gate.min_stabilized_nm - 0.35
            break
        if x <= -gate.min_stabilized_nm + 0.35:
            stab_ok = True
            break
    if not stab_ok:
        errs.append(f"stabilized final shorter than {gate.min_stabilized_nm:.1f} NM")
    return errs


def check_keep_outs(traj: Trajectory4D, keep_outs: Sequence[KeepOutZone]) -> list[str]:
    """Return names of any keep-out zones violated by ``traj``."""
    return [kz.name for kz in keep_outs if kz.violated_by(traj.xyz)]


def check_pair_separation(
    a: Trajectory4D,
    b: Trajectory4D,
    min_horiz_nm: float,
    min_vert_ft: float,
    dt_s: float = 2.0,
) -> tuple[bool, float, float]:
    """Check 4D pairwise separation between trajectories ``a`` and ``b``.

    Returns ``(ok, worst_horiz_nm_when_vert_violated, min_vert_ft_when_horiz_violated)``.
    """
    t0 = max(float(a.t_s[0]), float(b.t_s[0]))
    t1 = min(float(a.t_s[-1]), float(b.t_s[-1]))
    if t1 <= t0:
        return True, math.inf, math.inf
    n_steps = max(2, int(math.ceil((t1 - t0) / dt_s)) + 1)
    grid_t = np.linspace(t0, t1, n_steps)

    xa = np.interp(grid_t, a.t_s, a.xyz[:, 0])
    ya = np.interp(grid_t, a.t_s, a.xyz[:, 1])
    za = np.interp(grid_t, a.t_s, a.xyz[:, 2])
    xb = np.interp(grid_t, b.t_s, b.xyz[:, 0])
    yb = np.interp(grid_t, b.t_s, b.xyz[:, 1])
    zb = np.interp(grid_t, b.t_s, b.xyz[:, 2])

    dh = np.hypot(xa - xb, ya - yb)
    dv = np.abs(za - zb)
    conflict = (dh < min_horiz_nm) & (dv < min_vert_ft)
    if np.any(conflict):
        idx = int(np.argmin(dh + np.where(conflict, 0.0, 1e9)))
        return False, float(dh[idx]), float(dv[idx])
    return True, float(np.min(dh)), float(np.min(dv))


def check_trajectory_against_scheduled(
    candidate: Trajectory4D,
    candidate_wake: WakeClass,
    scheduled: Sequence[tuple[Trajectory4D, WakeClass]],
    env: TmaEnvironment,
    *,
    require_on_chart: bool = False,
) -> tuple[bool, list[str]]:
    """Hard feasibility check for one candidate trajectory against already-scheduled traffic."""
    reasons: list[str] = []
    if require_on_chart and candidate.off_chart:
        reasons.append("off-chart intervention disallowed in chart-only mode")
    if not (candidate.strangetide_feasible and candidate.reached_gate):
        reasons.append(f"strangetide infeasible ({candidate.status_detail})")
    reasons.extend(check_faf_gate(candidate, env.faf_gate))
    for kz_name in check_keep_outs(candidate, env.keep_outs):
        reasons.append(f"keep-out violation: {kz_name}")
    if reasons:
        return False, reasons

    for other, other_wake in scheduled:
        # Determine leader/follower by FAF arrival time
        if other.faf_time_s <= candidate.faf_time_s:
            min_h = env.horiz_sep(other_wake, candidate_wake)
            min_t = env.time_sep(other_wake, candidate_wake)
            dt_faf = candidate.faf_time_s - other.faf_time_s
        else:
            min_h = env.horiz_sep(candidate_wake, other_wake)
            min_t = env.time_sep(candidate_wake, other_wake)
            dt_faf = other.faf_time_s - candidate.faf_time_s
        if dt_faf < min_t - 1.0:
            reasons.append(
                f"FAF time sep {dt_faf:.1f}s < {min_t:.1f}s with {other.flight_id}"
            )
            return False, reasons
        ok, dh, dv = check_pair_separation(
            candidate, other, min_horiz_nm=min_h, min_vert_ft=env.vertical_sep_ft
        )
        if not ok:
            reasons.append(
                f"4D sep conflict with {other.flight_id} (dh={dh:.2f}NM < {min_h:.1f}NM, dv={dv:.0f}ft)"
            )
            return False, reasons
    return True, []


def check_wave_feasibility(
    wave: ArrivalWave,
    trajectories: Mapping[str, Trajectory4D],
    env: TmaEnvironment,
    *,
    require_on_chart: bool = False,
) -> FeasibilityReport:
    """Hard wave acceptance rule (plan §3.2): all flights served + all hard checks pass."""
    missing = [f.flight_id for f in wave.flights if f.flight_id not in trajectories]
    sim_failures: list[str] = []
    gate_failures: list[str] = []
    keepout_violations: list[str] = []
    sep_conflicts: list[tuple[str, str, float, float]] = []
    reasons: list[str] = []
    n_off_chart = 0

    if missing:
        reasons.append(f"missing {len(missing)} flights")

    present = [f for f in wave.flights if f.flight_id in trajectories]
    for f in present:
        tr = trajectories[f.flight_id]
        if tr.off_chart:
            n_off_chart += 1
            if require_on_chart:
                reasons.append(f"{f.flight_id}: off-chart intervention")
        if not (tr.strangetide_feasible and tr.reached_gate):
            sim_failures.append(f.flight_id)
            reasons.append(f"{f.flight_id}: sim failed ({tr.status_detail})")
        g_errs = check_faf_gate(tr, env.faf_gate)
        if g_errs:
            gate_failures.append(f.flight_id)
            reasons.append(f"{f.flight_id}: gate ({'; '.join(g_errs)})")
        kz_hits = check_keep_outs(tr, env.keep_outs)
        if kz_hits:
            keepout_violations.append(f.flight_id)
            reasons.append(f"{f.flight_id}: keep-out ({', '.join(kz_hits)})")

    for i in range(len(present)):
        fi = present[i]
        ti = trajectories[fi.flight_id]
        for j in range(i + 1, len(present)):
            fj = present[j]
            tj = trajectories[fj.flight_id]
            if ti.faf_time_s <= tj.faf_time_s:
                min_h = env.horiz_sep(fi.wake, fj.wake)
                min_t = env.time_sep(fi.wake, fj.wake)
                dt_faf = tj.faf_time_s - ti.faf_time_s
            else:
                min_h = env.horiz_sep(fj.wake, fi.wake)
                min_t = env.time_sep(fj.wake, fi.wake)
                dt_faf = ti.faf_time_s - tj.faf_time_s
            if dt_faf < min_t - 1.0:
                sep_conflicts.append((fi.flight_id, fj.flight_id, 0.0, 0.0))
                reasons.append(
                    f"{fi.flight_id}/{fj.flight_id}: FAF spacing {dt_faf:.1f}s < {min_t:.1f}s"
                )
                continue
            ok, dh, dv = check_pair_separation(
                ti, tj, min_horiz_nm=min_h, min_vert_ft=env.vertical_sep_ft
            )
            if not ok:
                sep_conflicts.append((fi.flight_id, fj.flight_id, dh, dv))
                reasons.append(
                    f"{fi.flight_id}/{fj.flight_id}: 4D sep dh={dh:.2f}NM, dv={dv:.0f}ft"
                )

    feasible = (
        not missing
        and not sim_failures
        and not gate_failures
        and not keepout_violations
        and not sep_conflicts
        and (not require_on_chart or n_off_chart == 0)
    )
    return FeasibilityReport(
        feasible=feasible,
        reasons=tuple(reasons),
        missing_flights=tuple(missing),
        sim_failures=tuple(sim_failures),
        gate_failures=tuple(gate_failures),
        keepout_violations=tuple(keepout_violations),
        separation_conflicts=tuple(sep_conflicts),
        n_off_chart=n_off_chart,
    )


def count_coaltitude_crossings(
    trajectories: Sequence[Trajectory4D],
    vertical_thresh_ft: float = DEFAULT_VERTICAL_SEP_FT,
    exclude_final_nm: float = 4.5,
) -> int:
    """Count geometric lateral crossings between trajectories with < vertical_thresh_ft sep.

    Excludes the shared final approach axis (``x >= -exclude_final_nm`` and ``|y| <= 1.0``)
    so merging onto final is not penalized as a crossing.
    """
    n = len(trajectories)
    if n < 2:
        return 0
    # Downsample polylines to ~1.5 NM segments for fast crossing detection
    polys: list[NDArray[np.float64]] = []
    for tr in trajectories:
        xyz = tr.xyz
        # Filter upstream of stabilized final
        mask = (xyz[:, 0] < -exclude_final_nm) | (np.abs(xyz[:, 1]) > 1.0)
        pts = xyz[mask]
        if len(pts) >= 2:
            step = max(1, len(pts) // 25)
            polys.append(pts[::step])
        else:
            polys.append(np.empty((0, 3)))

    crossings = 0
    for i in range(n):
        pi = polys[i]
        if len(pi) < 2:
            continue
        for j in range(i + 1, n):
            pj = polys[j]
            if len(pj) < 2:
                continue
            if _polylines_cross_coaltitude(pi, pj, vertical_thresh_ft):
                crossings += 1
    return crossings


def _polylines_cross_coaltitude(
    a: NDArray[np.float64], b: NDArray[np.float64], z_tol_ft: float
) -> bool:
    """True if any segment pair of ``a`` and ``b`` properly intersects laterally within ``z_tol_ft``."""
    # Bounding box pre-check
    if (
        a[:, 0].max() < b[:, 0].min()
        or b[:, 0].max() < a[:, 0].min()
        or a[:, 1].max() < b[:, 1].min()
        or b[:, 1].max() < a[:, 1].min()
    ):
        return False
    for ia in range(len(a) - 1):
        ax1, ay1, az1 = a[ia]
        ax2, ay2, az2 = a[ia + 1]
        dax, day = ax2 - ax1, ay2 - ay1
        for ib in range(len(b) - 1):
            bx1, by1, bz1 = b[ib]
            bx2, by2, bz2 = b[ib + 1]
            dbx, dby = bx2 - bx1, by2 - by1
            denom = dax * dby - day * dbx
            if abs(denom) < 1e-9:
                continue
            rx, ry = bx1 - ax1, by1 - ay1
            t = (rx * dby - ry * dbx) / denom
            u = (rx * day - ry * dax) / denom
            if -1e-9 <= t <= 1.0 + 1e-9 and -1e-9 <= u <= 1.0 + 1e-9:
                za = az1 + t * (az2 - az1)
                zb = bz1 + u * (bz2 - bz1)
                if abs(za - zb) < z_tol_ft:
                    return True
    return False


def flight_ops_cost(
    traj: Trajectory4D,
    nominal_faf_time_s: float,
    weights: OpsCostWeights,
    n_crossings: int = 0,
) -> float:
    """Soft operational cost ``J_ops,i`` for one feasible aircraft (plan §3.2)."""
    delay_s = max(0.0, traj.faf_time_s - nominal_faf_time_s)
    return float(
        weights.w_fuel * traj.fuel_kg
        + weights.w_delay * delay_s
        + weights.w_tok * traj.n_tokens
        + weights.w_cross * n_crossings
    )


def wave_ops_cost(
    trajectories: Mapping[str, Trajectory4D],
    nominal_faf_times: Mapping[str, float],
    env: TmaEnvironment,
) -> float:
    """Total soft operational cost ``J_ops(tau_b)`` over a feasible wave."""
    trajs = list(trajectories.values())
    w = env.cost_weights
    total = 0.0
    for fid, tr in trajectories.items():
        delay_s = max(0.0, tr.faf_time_s - nominal_faf_times[fid])
        total += w.w_fuel * tr.fuel_kg + w.w_delay * delay_s + w.w_tok * tr.n_tokens
    if w.w_cross > 0.0:
        total += w.w_cross * count_coaltitude_crossings(
            trajs, vertical_thresh_ft=env.vertical_sep_ft
        )
    return float(total)


def wave_occupancy(
    trajectories: Mapping[str, Trajectory4D],
    grid: Grid3D,
    *,
    exclude_final_nm: float | None = None,
) -> NDArray[np.float64]:
    """Sum of per-aircraft arc-length occupancy ``drho_b`` over a wave.

    If ``exclude_final_nm`` is provided, omits points on the mandatory stabilized
    final segment (``x >= -exclude_final_nm`` and ``|y| <= 1.0``) for upstream
    corridor reuse diagnostics (plan §6 M1).
    """
    out = grid.zeros()
    for tr in trajectories.values():
        xyz = tr.xyz
        if exclude_final_nm is not None:
            mask = (xyz[:, 0] < -exclude_final_nm) | (np.abs(xyz[:, 1]) > 1.0)
            xyz = xyz[mask]
        if len(xyz) >= 2:
            out += grid.occupancy(xyz)
    return out
