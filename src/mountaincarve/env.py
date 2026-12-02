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

# FAF time spacing is checked without hidden slack (float tolerance only)
FAF_SPACING_TOL_S = 1e-6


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

    def _in_polygon(self, xs: NDArray[np.float64], ys: NDArray[np.float64]) -> NDArray[np.bool_]:
        """Ray-casting point-in-polygon (2D); boundary points are ambiguous here."""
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
        return hit

    def contains_points(
        self, x_nm: NDArray[np.float64], y_nm: NDArray[np.float64], z_ft: NDArray[np.float64]
    ) -> NDArray[np.bool_]:
        """Vectorized ray-casting point-in-polygon check with altitude band test."""
        in_z = (z_ft >= self.z_min_ft) & (z_ft <= self.z_max_ft)
        inside = np.zeros(x_nm.shape, dtype=bool)
        if not np.any(in_z):
            return inside
        inside[in_z] = self._in_polygon(x_nm[in_z], y_nm[in_z])
        return inside

    def violated_by(self, xyz: NDArray[np.float64]) -> bool:
        """Exact test of the piecewise-linear path ``xyz`` (n, 3) against the zone.

        Each segment is clipped to the altitude band (z is linear along a segment), then the
        clipped 2D segment violates the zone if either end is inside the polygon or it meets
        any polygon edge. Boundary contact counts as a violation.
        """
        if len(xyz) == 0:
            return False
        if np.any(self.contains_points(xyz[:, 0], xyz[:, 1], xyz[:, 2])):
            return True
        if len(xyz) < 2:
            return False
        p, q = xyz[:-1], xyz[1:]
        d = q - p
        dz = d[:, 2]
        flat = np.abs(dz) < 1e-12
        with np.errstate(divide="ignore", invalid="ignore"):
            s1 = (self.z_min_ft - p[:, 2]) / dz
            s2 = (self.z_max_ft - p[:, 2]) / dz
        lo = np.where(flat, 0.0, np.maximum(0.0, np.minimum(s1, s2)))
        hi = np.where(flat, 1.0, np.minimum(1.0, np.maximum(s1, s2)))
        band = (p[:, 2] >= self.z_min_ft) & (p[:, 2] <= self.z_max_ft)
        valid = np.where(flat, band, lo <= hi)
        if not np.any(valid):
            return False
        p, d, lo, hi = p[valid], d[valid], lo[valid], hi[valid]
        ax = p[:, 0] + lo * d[:, 0]
        ay = p[:, 1] + lo * d[:, 1]
        bx = p[:, 0] + hi * d[:, 0]
        by = p[:, 1] + hi * d[:, 1]
        if np.any(self._in_polygon(ax, ay)) or np.any(self._in_polygon(bx, by)):
            return True

        def orient(px, py, qx, qy, rx, ry):  # noqa: ANN001, ANN202
            o = (qx - px) * (ry - py) - (qy - py) * (rx - px)
            return np.where(np.abs(o) < 1e-12, 0.0, o)

        poly = self.polygon_nm
        n = len(poly)
        for i in range(n):
            e1x, e1y = poly[i]
            e2x, e2y = poly[(i + 1) % n]
            o1 = orient(ax, ay, bx, by, e1x, e1y)
            o2 = orient(ax, ay, bx, by, e2x, e2y)
            o3 = orient(e1x, e1y, e2x, e2y, ax, ay)
            o4 = orient(e1x, e1y, e2x, e2y, bx, by)
            hit = (o1 * o2 <= 0.0) & (o3 * o4 <= 0.0)
            col = (o1 == 0.0) & (o2 == 0.0)
            bbox = (
                (np.maximum(ax, bx) >= min(e1x, e2x))
                & (np.minimum(ax, bx) <= max(e1x, e2x))
                & (np.maximum(ay, by) >= min(e1y, e2y))
                & (np.minimum(ay, by) <= max(e1y, e2y))
            )
            hit = np.where(col, bbox & (o3 == 0.0), hit)
            if np.any(hit):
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
    stabilized_len_tol_nm: float = 0.1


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


# FAA simultaneous independent parallel approach minimum centerline spacing:
# 4,300 ft ≈ 0.708 NM (FAA JO 7110.65 §5-9-7). Used as an opt-in airport-specific
# parameter on TmaEnvironment (e.g., KDFW 18R/17C at 1.45 NM and 17C/17L at 0.82 NM).
FAA_INDEPENDENT_PARALLEL_SEP_NM = 0.71
PARALLEL_COURSE_TOL_DEG = 1.0


@dataclass(frozen=True)
class RunwaySpec:
    """One active arrival runway represented in the shared TMA Cartesian frame.

    Local runway coordinates ``(lx, ly)`` have origin at ``(faf_x_nm, faf_y_nm)``,
    ``+lx`` along ``course_rad`` (inbound toward threshold), and ``+ly`` 90 deg left.
    The default ``RunwaySpec(ident="")`` is the identity transform matching the
    single-runway FAF frame.
    """

    ident: str
    faf_x_nm: float = 0.0
    faf_y_nm: float = 0.0
    course_rad: float = 0.0  # math angle in shared TMA frame (0.0 == +x)
    faf_gate: FafGate = field(default_factory=FafGate)

    @property
    def is_identity(self) -> bool:
        return (
            abs(self.faf_x_nm) < 1e-12
            and abs(self.faf_y_nm) < 1e-12
            and abs(self.course_rad) < 1e-12
        )

    def to_local(self, x_nm: float, y_nm: float) -> tuple[float, float]:
        if self.is_identity:
            return float(x_nm), float(y_nm)
        dx = x_nm - self.faf_x_nm
        dy = y_nm - self.faf_y_nm
        c, s = math.cos(self.course_rad), math.sin(self.course_rad)
        return float(dx * c + dy * s), float(-dx * s + dy * c)

    def to_global(self, lx_nm: float, ly_nm: float) -> tuple[float, float]:
        if self.is_identity:
            return float(lx_nm), float(ly_nm)
        c, s = math.cos(self.course_rad), math.sin(self.course_rad)
        return (
            float(self.faf_x_nm + lx_nm * c - ly_nm * s),
            float(self.faf_y_nm + lx_nm * s + ly_nm * c),
        )

    def to_local_xy(self, xy: NDArray[np.float64]) -> NDArray[np.float64]:
        arr = np.asarray(xy, dtype=float)
        if self.is_identity or len(arr) == 0:
            return arr
        dx = arr[:, 0] - self.faf_x_nm
        dy = arr[:, 1] - self.faf_y_nm
        c, s = math.cos(self.course_rad), math.sin(self.course_rad)
        return np.column_stack([dx * c + dy * s, -dx * s + dy * c])

    def to_global_xy(self, lxy: NDArray[np.float64]) -> NDArray[np.float64]:
        arr = np.asarray(lxy, dtype=float)
        if self.is_identity or len(arr) == 0:
            return arr
        c, s = math.cos(self.course_rad), math.sin(self.course_rad)
        return np.column_stack(
            [
                self.faf_x_nm + arr[:, 0] * c - arr[:, 1] * s,
                self.faf_y_nm + arr[:, 0] * s + arr[:, 1] * c,
            ]
        )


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
    runway: str = ""  # target runway ident (empty = env's default/single runway)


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

    n_structural: int = 0  # included in n_tokens
    runway: str = ""  # target runway ident (empty = env's default/single runway)

    @property
    def n_samples(self) -> int:
        return len(self.t_s)


@dataclass(frozen=True)
class TmaEnvironment:
    """Shared TMA geometry, grid, keep-outs, gate, and separation rules.

    Multi-runway environments populate ``runways`` with one :class:`RunwaySpec`
    per active landing runway in the shared TMA Cartesian frame.

    Airport-specific parallel-approach rule
    ---------------------------------------
    ``independent_parallel_sep_nm`` defaults to ``None`` (disabled: strict 3 NM
    horizontal / 1,000 ft vertical separation applies everywhere). Setting it to
    e.g. ``FAA_INDEPENDENT_PARALLEL_SEP_NM`` (0.71 NM ≈ 4,300 ft, KDFW-specific
    FAA JO 7110.65 §5-9-7 simultaneous independent parallel approach rule)
    waives the 3 NM horizontal separation between two aircraft *only* once both
    are established on distinct parallel final approach courses separated by at
    least ``independent_parallel_sep_nm``. Standard 3 NM / 1,000 ft separation
    remains strictly enforced everywhere else, including during turn-on to
    final, and FAF wake time spacing is always enforced per runway.
    """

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
    runways: tuple[RunwaySpec, ...] = ()
    # Opt-in airport-specific rule (e.g., 0.71 NM = 4,300 ft for KDFW independent
    # parallel runways 18R/17C [1.45 NM] and 17C/17L [0.82 NM]). None = disabled.
    independent_parallel_sep_nm: float | None = None

    def time_sep(self, leader: WakeClass, follower: WakeClass) -> float:
        return float(self.wake_time_sep_s[(leader, follower)])

    def horiz_sep(self, leader: WakeClass, follower: WakeClass) -> float:
        return float(self.wake_horiz_sep_nm[(leader, follower)])

    @property
    def is_multi_runway(self) -> bool:
        return len(self.runways) > 1

    def default_runway(self) -> RunwaySpec:
        if self.runways:
            return self.runways[0]
        return RunwaySpec(ident="", faf_x_nm=0.0, faf_y_nm=0.0, course_rad=0.0, faf_gate=self.faf_gate)

    def runway_spec(self, runway: str | None = None) -> RunwaySpec:
        """Resolve ``runway`` ident to its :class:`RunwaySpec` (falls back to default)."""
        if not runway:
            return self.default_runway()
        for rwy in self.runways:
            if rwy.ident == runway:
                return rwy
        if not self.runways:
            return RunwaySpec(
                ident=runway, faf_x_nm=0.0, faf_y_nm=0.0, course_rad=0.0, faf_gate=self.faf_gate
            )
        raise KeyError(f"Unknown runway {runway!r} in environment {self.name!r}")

    def runway_ident(self, runway: str | None = None) -> str:
        """Canonical runway identifier for grouping / same-runway checks."""
        return self.runway_spec(runway).ident

    def same_runway(self, rwy_a: str | None, rwy_b: str | None) -> bool:
        if not self.is_multi_runway:
            return True
        return self.runway_ident(rwy_a) == self.runway_ident(rwy_b)

    def stream_key(self, entry_fix: str, runway: str | None = None) -> str:
        """Canonical flow key: ``entry_fix`` on single-runway, ``entry_fix_runway`` on multi-runway."""
        if not self.is_multi_runway:
            return entry_fix
        ident = self.runway_ident(runway)
        return f"{entry_fix}_{ident}" if ident else entry_fix

    def are_independent_parallels(self, rwy_a: str | None, rwy_b: str | None) -> bool:
        """True iff ``rwy_a`` and ``rwy_b`` qualify for simultaneous independent parallel finals.

        Requires ``self.independent_parallel_sep_nm`` to be set (airport-specific
        opt-in, e.g. KDFW >= 0.71 NM / 4,300 ft), distinct runways, parallel courses
        within ``PARALLEL_COURSE_TOL_DEG``, and perpendicular centerline spacing
        >= ``self.independent_parallel_sep_nm``.
        """
        if self.independent_parallel_sep_nm is None or not self.is_multi_runway:
            return False
        ra = self.runway_spec(rwy_a)
        rb = self.runway_spec(rwy_b)
        if ra.ident == rb.ident:
            return False
        dcourse = abs(math.degrees(math.remainder(ra.course_rad - rb.course_rad, math.tau)))
        if dcourse > PARALLEL_COURSE_TOL_DEG:
            return False
        _, lat_sep_nm = ra.to_local(rb.faf_x_nm, rb.faf_y_nm)
        return abs(lat_sep_nm) >= self.independent_parallel_sep_nm


def env_is_multi_runway(env: object) -> bool:
    """Duck-typed check supporting both ``TmaEnvironment`` and ``SimpleNamespace`` test mocks."""
    return bool(getattr(env, "is_multi_runway", False))


def env_runway_spec(env: object, runway: str | None = None) -> RunwaySpec:
    """Resolve ``runway`` on ``env`` (falls back to identity ``RunwaySpec`` for test mocks)."""
    fn = getattr(env, "runway_spec", None)
    if callable(fn):
        return fn(runway)
    gate = getattr(env, "faf_gate", None) or FafGate()
    return RunwaySpec(ident=runway or "", faf_x_nm=0.0, faf_y_nm=0.0, course_rad=0.0, faf_gate=gate)


def env_runway_ident(env: object, runway: str | None = None) -> str:
    fn = getattr(env, "runway_ident", None)
    if callable(fn):
        return str(fn(runway))
    return runway or ""


def env_same_runway(env: object, rwy_a: str | None, rwy_b: str | None) -> bool:
    fn = getattr(env, "same_runway", None)
    if callable(fn):
        return bool(fn(rwy_a, rwy_b))
    return True


def env_stream_key(env: object, entry_fix: str, runway: str | None = None) -> str:
    fn = getattr(env, "stream_key", None)
    if callable(fn):
        return str(fn(entry_fix, runway))
    return entry_fix


def env_are_independent_parallels(env: object, rwy_a: str | None, rwy_b: str | None) -> bool:
    fn = getattr(env, "are_independent_parallels", None)
    if callable(fn):
        return bool(fn(rwy_a, rwy_b))
    return False


@dataclass(frozen=True)
class FeasibilityReport:
    """Result of the hard wave acceptance rule (plan §3.2)."""

    feasible: bool
    reasons: tuple[str, ...] = ()
    missing_flights: tuple[str, ...] = ()
    sim_failures: tuple[str, ...] = ()
    gate_failures: tuple[str, ...] = ()
    keepout_violations: tuple[str, ...] = ()
    # (a, b, min_h_nm, min_v_ft)
    separation_conflicts: tuple[tuple[str, str, float, float], ...] = ()
    n_off_chart: int = 0
    # (a, b, dt_faf_s, min_t_s): FAF time-spacing failures (kept apart from 4D conflicts)
    faf_spacing_violations: tuple[tuple[str, str, float, float], ...] = ()


def stabilized_final_length_nm(
    traj: Trajectory4D, gate: FafGate, runway: RunwaySpec | None = None
) -> float:
    """Along-track length (NM) of the stabilized final ending at the trajectory end.

    Walks back from the last sample over the flown ground track (in ``runway`` local
    coordinates when provided). A segment belongs to the stabilized final if both ends
    satisfy ``|ly| <= final_xtrack_tol_nm``, ``lx`` strictly increases and the track angle
    ``atan2(dly, dlx)`` is within ``final_heading_tol_deg`` of the inbound course (+lx).
    On the first failing segment the corridor entry is interpolated when only the cross-track
    limit is violated, so coarse sampling does not under-count.
    """
    xy = runway.to_local_xy(traj.xyz[:, :2]) if runway is not None else traj.xyz[:, :2]
    if len(xy) >= 2:  # drop exactly repeated consecutive points
        keep = np.concatenate(([True], np.any(np.diff(xy, axis=0) != 0.0, axis=1)))
        xy = xy[keep]
    if len(xy) < 2:
        return 0.0
    tol_y = gate.final_xtrack_tol_nm
    d = np.diff(xy, axis=0)
    dx, dy = d[:, 0], d[:, 1]
    ang = np.degrees(np.arctan2(dy, dx))
    shape_ok = (dx > 0.0) & (np.abs(ang) <= gate.final_heading_tol_deg)
    y_in = np.abs(xy[:, 1]) <= tol_y
    seg_ok = shape_ok & y_in[:-1] & y_in[1:]
    bad = np.flatnonzero(~seg_ok)
    k = int(bad[-1]) if len(bad) else -1  # last failing segment (-1: none)
    length = float(xy[-1, 0] - xy[k + 1, 0])  # segments k+1.. all ok
    if k >= 0 and shape_ok[k] and y_in[k + 1] and not y_in[k]:
        y0, y1 = float(xy[k, 1]), float(xy[k + 1, 1])
        s0 = (math.copysign(tol_y, y0) - y0) / (y1 - y0)
        length += (1.0 - s0) * float(dx[k])
    return length


def _established_on_final_time_s(
    traj: Trajectory4D, gate: FafGate, runway: RunwaySpec | None = None
) -> float:
    """Earliest time ``t_est`` from which ``traj`` stays continuously stabilized to the FAF.

    Uses the exact same local-runway stabilization criteria as
    :func:`stabilized_final_length_nm`. Returns ``+inf`` if the trajectory is not
    stabilized at its end. Used by the opt-in independent parallel final rule
    (KDFW-specific FAA simultaneous independent parallel approaches) to waive
    3 NM horizontal separation *only* after both parallel-runway aircraft are
    established on their respective final approach courses.
    """
    xy = runway.to_local_xy(traj.xyz[:, :2]) if runway is not None else traj.xyz[:, :2]
    t_s = traj.t_s
    if len(xy) >= 2:
        keep = np.concatenate(([True], np.any(np.diff(xy, axis=0) != 0.0, axis=1)))
        xy = xy[keep]
        t_s = t_s[keep]
    if len(xy) < 2:
        return math.inf
    tol_y = gate.final_xtrack_tol_nm
    d = np.diff(xy, axis=0)
    dx, dy = d[:, 0], d[:, 1]
    ang = np.degrees(np.arctan2(dy, dx))
    shape_ok = (dx > 0.0) & (np.abs(ang) <= gate.final_heading_tol_deg)
    y_in = np.abs(xy[:, 1]) <= tol_y
    seg_ok = shape_ok & y_in[:-1] & y_in[1:]
    if not seg_ok[-1]:
        return math.inf
    bad = np.flatnonzero(~seg_ok)
    k = int(bad[-1]) if len(bad) else -1
    if k < 0:
        return float(t_s[0])
    if shape_ok[k] and y_in[k + 1] and not y_in[k]:
        y0, y1 = float(xy[k, 1]), float(xy[k + 1, 1])
        s0 = (math.copysign(tol_y, y0) - y0) / (y1 - y0)
        return float(t_s[k] + s0 * (t_s[k + 1] - t_s[k]))
    return float(t_s[k + 1])


def check_faf_gate(
    traj: Trajectory4D, gate: FafGate, runway: RunwaySpec | None = None
) -> list[str]:
    """Verify FAF altitude/speed gate and stabilized final segment."""
    errs: list[str] = []
    if traj.n_samples < 2:
        return ["trajectory has fewer than 2 samples"]
    end_x, end_y, end_z = traj.xyz[-1]
    if runway is not None:
        end_x, end_y = runway.to_local(float(end_x), float(end_y))
    dist_faf = math.hypot(end_x, end_y)
    if dist_faf > gate.faf_capture_radius_nm:
        errs.append(f"end point {dist_faf:.2f} NM from FAF (> {gate.faf_capture_radius_nm} NM)")
    if not (gate.alt_min_ft <= end_z <= gate.alt_max_ft):
        errs.append(
            f"FAF alt {end_z:.0f} ft outside [{gate.alt_min_ft:.0f}, {gate.alt_max_ft:.0f}]"
        )
    end_cas = float(traj.cas_kt[-1])
    if not (gate.cas_min_kt <= end_cas <= gate.cas_max_kt):
        errs.append(
            f"FAF CAS {end_cas:.1f} kt outside [{gate.cas_min_kt:.0f}, {gate.cas_max_kt:.0f}]"
        )

    stab = stabilized_final_length_nm(traj, gate, runway=runway)
    if stab < gate.min_stabilized_nm - gate.stabilized_len_tol_nm:
        errs.append(f"stabilized final {stab:.2f} NM shorter than {gate.min_stabilized_nm:.1f} NM")
    return errs


def check_keep_outs(traj: Trajectory4D, keep_outs: Sequence[KeepOutZone]) -> list[str]:
    """Return names of any keep-out zones violated by ``traj``."""
    return [kz.name for kz in keep_outs if kz.violated_by(traj.xyz)]


# --------------------------------------------------------------------------------------
# Continuous 4D pair separation (exact for piecewise-linear trajectories)
# --------------------------------------------------------------------------------------


def _merged_times(a: Trajectory4D, b: Trajectory4D) -> NDArray[np.float64] | None:
    """Merged sample times of ``a`` and ``b`` over their overlap (None if disjoint)."""
    t0 = max(float(a.t_s[0]), float(b.t_s[0]))
    t1 = min(float(a.t_s[-1]), float(b.t_s[-1]))
    if t1 < t0:
        return None
    if t1 == t0:
        return np.array([t0, t0])
    tt = np.union1d(a.t_s, b.t_s)
    tt = tt[(tt > t0) & (tt < t1)]
    return np.concatenate(([t0], tt, [t1]))


def _relative_states(
    a: Trajectory4D, b: Trajectory4D, tt: NDArray[np.float64]
) -> NDArray[np.float64]:
    """Relative (a - b) x, y, z at times ``tt`` as an (n, 3) array."""
    out = np.empty((len(tt), 3))
    for k in range(3):
        out[:, k] = np.interp(tt, a.t_s, a.xyz[:, k]) - np.interp(tt, b.t_s, b.xyz[:, k])
    return out


def _scan_intervals(
    rel: NDArray[np.float64], h: NDArray[np.float64], min_vert_ft: float
) -> tuple[bool, float, float, float]:
    """Exact conflict scan over the intervals between consecutive rows of ``rel``.

    Relative position and altitude are linear on each interval, so the sub-interval where
    ``|dz| < min_vert_ft`` is found in closed form and the horizontal distance minimized
    analytically on it. ``h`` is the horizontal minimum applying on each interval.
    Returns ``(ok, dh, dv, h_at)`` (see :func:`check_pair_separation`).
    """
    r0, r1 = rel[:-1, :2], rel[1:, :2]
    dz0, dz1 = rel[:-1, 2], rel[1:, 2]
    dr = r1 - r0
    dzd = dz1 - dz0
    big = math.inf

    # sub-interval [vlo, vhi] with |dz| < min_vert_ft
    const_z = np.abs(dzd) < 1e-9
    with np.errstate(divide="ignore", invalid="ignore"):
        ua = (-min_vert_ft - dz0) / dzd
        ub = (min_vert_ft - dz0) / dzd
    vlo = np.where(const_z, np.where(np.abs(dz0) < min_vert_ft, 0.0, 1.0), np.minimum(ua, ub))
    vhi = np.where(const_z, np.where(np.abs(dz0) < min_vert_ft, 1.0, 0.0), np.maximum(ua, ub))
    vlo = np.maximum(vlo, 0.0)
    vhi = np.minimum(vhi, 1.0)
    vvalid = vlo < vhi

    a_q = np.einsum("ij,ij->i", dr, dr)
    b_h = np.einsum("ij,ij->i", r0, dr)
    with np.errstate(divide="ignore", invalid="ignore"):
        u_star = np.where(a_q > 1e-18, -b_h / a_q, vlo)
    u = np.clip(u_star, vlo, vhi)
    rv = r0 + u[:, None] * dr
    dh = np.hypot(rv[:, 0], rv[:, 1])
    dz_at = np.abs(dz0 + u * dzd)
    dh_v = np.where(vvalid, dh, big)

    conflict = vvalid & (dh < h)
    if np.any(conflict):
        idx = int(np.argmin(np.where(conflict, dh_v, big)))
        return False, float(dh_v[idx]), float(dz_at[idx]), float(h[idx])

    # pass: smallest dh while vertically violated; smallest |dz| while horizontally violated
    i_min = int(np.argmin(dh_v))
    dh_pass = float(dh_v[i_min])
    h_at = float(h[i_min]) if math.isfinite(dh_pass) else float(np.max(h))
    c_q = np.einsum("ij,ij->i", r0, r0) - h * h
    b_q = 2.0 * b_h
    disc = b_q * b_q - 4.0 * a_q * c_q
    sq = np.sqrt(np.maximum(disc, 0.0))
    with np.errstate(divide="ignore", invalid="ignore"):
        hlo = (-b_q - sq) / (2.0 * a_q)
        hhi = (-b_q + sq) / (2.0 * a_q)
    flat_h = a_q <= 1e-18
    hlo = np.maximum(np.where(flat_h, 0.0, hlo), 0.0)
    hhi = np.minimum(np.where(flat_h, 1.0, hhi), 1.0)
    hvalid = np.where(flat_h, c_q < 0.0, (disc > 0.0) & (hlo < hhi))
    d_lo = dz0 + hlo * dzd
    d_hi = dz0 + hhi * dzd
    mn = np.where(d_lo * d_hi <= 0.0, 0.0, np.minimum(np.abs(d_lo), np.abs(d_hi)))
    mn = np.where(hvalid, mn, big)
    return True, dh_pass, float(np.min(mn)), h_at


def check_pair_separation(
    a: Trajectory4D,
    b: Trajectory4D,
    min_horiz_nm: float,
    min_vert_ft: float,
    dt_s: float = 2.0,
) -> tuple[bool, float, float]:
    """Check 4D pairwise separation between trajectories ``a`` and ``b``.

    Exact for piecewise-linear trajectories (``dt_s`` is accepted for compatibility and
    ignored). A conflict is a time at which both ``dh < min_horiz_nm`` and
    ``|dz| < min_vert_ft``. A single-instant overlap is checked as an instant.

    Returns ``(ok, dh, dv)``. On a conflict, ``dh`` is the smallest horizontal distance found
    while vertically violated and ``dv`` the vertical separation at that instant. On a pass,
    ``dh`` is the smallest horizontal distance while vertically violated (inf if never) and
    ``dv`` the smallest vertical separation while horizontally violated (inf if never).
    Trajectories with no time overlap pass with ``(True, inf, inf)``.
    """
    tt = _merged_times(a, b)
    if tt is None:
        return True, math.inf, math.inf
    rel = _relative_states(a, b, tt)
    h = np.full(len(tt) - 1, float(min_horiz_nm))
    ok, dh, dv, _ = _scan_intervals(rel, h, float(min_vert_ft))
    return ok, dh, dv


def _remaining_path_nm(traj: Trajectory4D, tt: NDArray[np.float64]) -> NDArray[np.float64]:
    """Horizontal arc length from each time in ``tt`` to the last sample of ``traj``."""
    seg = np.hypot(np.diff(traj.xyz[:, 0]), np.diff(traj.xyz[:, 1]))
    cum = np.concatenate(([0.0], np.cumsum(seg)))
    return cum[-1] - np.interp(tt, traj.t_s, cum)


def pair_min_horiz_sep_nm(
    a: Trajectory4D,
    a_wake: WakeClass,
    b: Trajectory4D,
    b_wake: WakeClass,
    env: TmaEnvironment,
    tt: NDArray[np.float64],
) -> NDArray[np.float64]:
    """Horizontal minimum on each interval of ``tt`` from the wake of the aircraft ahead.

    "Ahead" means the smaller remaining horizontal path distance to the aircraft's own
    trajectory end, evaluated at the interval midpoint (callers should include the leader
    crossover times in ``tt``). Ties use the larger of the two minima.
    """
    h_ab = env.horiz_sep(a_wake, b_wake)  # a ahead of b
    h_ba = env.horiz_sep(b_wake, a_wake)  # b ahead of a
    mid = 0.5 * (tt[:-1] + tt[1:])
    ra = _remaining_path_nm(a, mid)
    rb = _remaining_path_nm(b, mid)
    return np.where(ra < rb - 1e-9, h_ab, np.where(rb < ra - 1e-9, h_ba, max(h_ab, h_ba)))


def check_pair_separation_wake(
    a: Trajectory4D,
    a_wake: WakeClass,
    b: Trajectory4D,
    b_wake: WakeClass,
    env: TmaEnvironment,
) -> tuple[bool, float, float, float]:
    """Continuous 4D separation with the horizontal minimum set by who is physically ahead.

    Like :func:`check_pair_separation` but the minimum is
    ``env.horiz_sep(wake_ahead, wake_behind)`` and may change over time (overtaking).
    Returns ``(ok, dh, dv, h_req)`` where ``h_req`` is the minimum in force at the reported
    instant (on a pass with no vertical violation, the larger of the two minima).

    Airport-specific independent parallel final waiver: when
    ``env.are_independent_parallels(a.runway, b.runway)`` is True (opt-in via
    ``env.independent_parallel_sep_nm``, e.g. KDFW >= 0.71 NM / 4,300 ft per FAA
    JO 7110.65 §5-9-7), 3 NM horizontal separation is waived strictly for
    ``t >= max(t_est_a, t_est_b)`` once BOTH aircraft are established on their
    respective parallel final approach courses. Full 4D separation (3 NM horizontal
    OR 1,000 ft vertical) remains strictly enforced everywhere before both are
    established, including during turn-on to final.
    """
    h_ab = env.horiz_sep(a_wake, b_wake)
    h_ba = env.horiz_sep(b_wake, a_wake)
    tt = _merged_times(a, b)
    if tt is None:
        return True, math.inf, math.inf, max(h_ab, h_ba)
    if env_are_independent_parallels(env, a.runway, b.runway):
        ra = env_runway_spec(env, a.runway)
        rb = env_runway_spec(env, b.runway)
        t_est_a = _established_on_final_time_s(a, ra.faf_gate, ra)
        t_est_b = _established_on_final_time_s(b, rb.faf_gate, rb)
        t_waive = max(t_est_a, t_est_b)
        if math.isfinite(t_waive) and t_waive < float(tt[-1]):
            if t_waive <= float(tt[0]):
                return True, math.inf, math.inf, max(h_ab, h_ba)
            tt = np.concatenate((tt[tt < t_waive], [t_waive]))
    if h_ab != h_ba and len(tt) > 2:
        # add the times at which the leader changes so each interval has one leader
        diff = _remaining_path_nm(a, tt) - _remaining_path_nm(b, tt)
        d0, d1 = diff[:-1], diff[1:]
        cross = (d0 * d1) < 0.0
        if np.any(cross):
            t_c = tt[:-1][cross] + (tt[1:][cross] - tt[:-1][cross]) * d0[cross] / (
                d0[cross] - d1[cross]
            )
            tt = np.union1d(tt, t_c)
    rel = _relative_states(a, b, tt)
    h = pair_min_horiz_sep_nm(a, a_wake, b, b_wake, env, tt)
    return _scan_intervals(rel, h, float(env.vertical_sep_ft))


def _faf_order_spacing(
    a: Trajectory4D, a_wake: WakeClass, b: Trajectory4D, b_wake: WakeClass, env: TmaEnvironment
) -> tuple[float, float]:
    """``(dt_faf_s, min_t_s)`` for the pair, leader chosen by FAF time."""
    if a.faf_time_s <= b.faf_time_s:
        return b.faf_time_s - a.faf_time_s, env.time_sep(a_wake, b_wake)
    return a.faf_time_s - b.faf_time_s, env.time_sep(b_wake, a_wake)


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
    rwy = env_runway_spec(env, candidate.runway)
    reasons.extend(check_faf_gate(candidate, rwy.faf_gate, runway=rwy))
    for kz_name in check_keep_outs(candidate, env.keep_outs):
        reasons.append(f"keep-out violation: {kz_name}")
    if reasons:
        return False, reasons

    for other, other_wake in scheduled:
        # FAF wake time spacing applies strictly per runway (same-runway pairs only).
        if env_same_runway(env, other.runway, candidate.runway):
            dt_faf, min_t = _faf_order_spacing(other, other_wake, candidate, candidate_wake, env)
            if dt_faf < min_t - FAF_SPACING_TOL_S:
                reasons.append(f"FAF time sep {dt_faf:.1f}s < {min_t:.1f}s with {other.flight_id}")
                return False, reasons
        # horizontal minimum follows who is physically ahead at each time
        ok, dh, dv, h_req = check_pair_separation_wake(
            other, other_wake, candidate, candidate_wake, env
        )
        if not ok:
            reasons.append(
                f"4D sep conflict with {other.flight_id} "
                f"(dh={dh:.2f}NM < {h_req:.1f}NM, dv={dv:.0f}ft)"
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
    spacing_viol: list[tuple[str, str, float, float]] = []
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
        rwy = env_runway_spec(env, tr.runway or f.runway)
        g_errs = check_faf_gate(tr, rwy.faf_gate, runway=rwy)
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
        rwy_i = ti.runway or fi.runway
        for j in range(i + 1, len(present)):
            fj = present[j]
            tj = trajectories[fj.flight_id]
            rwy_j = tj.runway or fj.runway
            if env_same_runway(env, rwy_i, rwy_j):
                dt_faf, min_t = _faf_order_spacing(ti, fi.wake, tj, fj.wake, env)
                if dt_faf < min_t - FAF_SPACING_TOL_S:
                    spacing_viol.append((fi.flight_id, fj.flight_id, dt_faf, min_t))
                    reasons.append(
                        f"{fi.flight_id}/{fj.flight_id}: FAF spacing {dt_faf:.1f}s < {min_t:.1f}s"
                    )
            ti_chk = ti if ti.runway == rwy_i else Trajectory4D(**{**ti.__dict__, "runway": rwy_i})
            tj_chk = tj if tj.runway == rwy_j else Trajectory4D(**{**tj.__dict__, "runway": rwy_j})
            ok, dh, dv, _ = check_pair_separation_wake(ti_chk, fi.wake, tj_chk, fj.wake, env)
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
        and not spacing_viol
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
        faf_spacing_violations=tuple(spacing_viol),
    )


# --------------------------------------------------------------------------------------
# Co-altitude crossings and occupancy (segment-wise exclusion of the shared final)
# --------------------------------------------------------------------------------------

_CUT_TOL_NM = 1e-6
_Run = tuple[NDArray[np.float64], NDArray[np.float64]]  # (polyline (k, 3), clipped ends (c, 2))


def _outside_final_runs(
    xyz: NDArray[np.float64], exclude_final_nm: float, runway: RunwaySpec | None = None
) -> list[_Run]:
    """Contiguous polyline runs of ``xyz`` outside the final box, clipped at its boundary.

    The excluded box is ``lx >= -exclude_final_nm`` and ``|ly| <= 1.0`` in ``runway``'s
    local frame (defaulting to the global frame when ``runway`` is None or identity).
    Each segment is clipped exactly (no vertex masking, so no phantom segment joins
    non-adjacent points). Returns ``(run_xyz (k, 3), cut_xy (c, 2))`` in global TMA
    coordinates with ``cut_xy`` the run ends lying on the box boundary.
    """
    if len(xyz) < 2:
        return []
    use_local = runway is not None and not runway.is_identity
    work = (
        np.column_stack([runway.to_local_xy(xyz[:, :2]), xyz[:, 2]])
        if use_local and runway is not None
        else xyz
    )
    p, q = work[:-1], work[1:]
    d = q - p
    m = len(p)
    smin = np.zeros(m)
    smax = np.ones(m)
    empty = np.zeros(m, dtype=bool)
    for k, low, high in ((0, -exclude_final_nm, np.inf), (1, -1.0, 1.0)):
        p0, dd = p[:, k], d[:, k]
        moving = np.abs(dd) > 1e-12
        with np.errstate(divide="ignore", invalid="ignore"):
            s_a = (low - p0) / dd
            s_b = (high - p0) / dd
        smin = np.maximum(smin, np.where(moving, np.minimum(s_a, s_b), -np.inf))
        smax = np.minimum(smax, np.where(moving, np.maximum(s_a, s_b), np.inf))
        empty |= ~moving & ((p0 < low) | (p0 > high))
    inside = ~empty & (smin <= smax)
    eps = 1e-9
    # outside pieces of each segment: [0, smin] and [smax, 1]; whole segment if never inside
    a0 = np.zeros(m)
    a1 = np.where(inside, smin, 1.0)
    b0 = np.where(inside, smax, 1.0)
    b1 = np.ones(m)
    a_ok = (a1 - a0) > eps
    b_ok = inside & ((b1 - b0) > eps)
    seg = np.repeat(np.arange(m), 2)
    s_lo = np.column_stack([a0, b0]).ravel()
    s_hi = np.column_stack([a1, b1]).ravel()
    keep = np.column_stack([a_ok, b_ok]).ravel()
    seg, s_lo, s_hi = seg[keep], s_lo[keep], s_hi[keep]
    if len(seg) == 0:
        return []
    start = p[seg] + s_lo[:, None] * d[seg]
    end = p[seg] + s_hi[:, None] * d[seg]
    joined = (seg[1:] == seg[:-1] + 1) & (s_hi[:-1] >= 1.0 - eps) & (s_lo[1:] <= eps)
    brk = np.flatnonzero(~joined) + 1
    lows = np.concatenate(([0], brk))
    highs = np.concatenate((brk, [len(seg)]))
    runs: list[_Run] = []
    for lo_i, hi_i in zip(lows, highs, strict=True):
        pts = np.vstack([start[lo_i:hi_i], end[hi_i - 1][None, :]])
        # run ends lying on the box boundary (clip points or vertices exactly on it)
        cut_pts = [
            pt[:2]
            for pt in (pts[0], pts[-1])
            if pt[0] >= -exclude_final_nm - _CUT_TOL_NM and abs(pt[1]) <= 1.0 + _CUT_TOL_NM
        ]
        cut_arr = np.array(cut_pts, dtype=float).reshape(-1, 2)
        if use_local and runway is not None:
            pts = np.column_stack([runway.to_global_xy(pts[:, :2]), pts[:, 2]])
            if len(cut_arr):
                cut_arr = runway.to_global_xy(cut_arr)
        runs.append((pts, cut_arr))
    return runs


def _prepare_crossing_runs(
    traj: Trajectory4D, exclude_final_nm: float, runway: RunwaySpec | None = None
) -> list[_Run]:
    """Clipped runs downsampled to ~25 vertices each, always keeping a run's last vertex."""
    out: list[_Run] = []
    for pts, cut_pts in _outside_final_runs(traj.xyz, exclude_final_nm, runway=runway):
        step = max(1, len(pts) // 25)
        idx = np.arange(0, len(pts), step)
        if idx[-1] != len(pts) - 1:
            idx = np.append(idx, len(pts) - 1)
        out.append((pts[idx], cut_pts))
    return out


def _runs_cross(runs_a: list[_Run], runs_b: list[_Run], z_tol_ft: float) -> bool:
    return any(
        _polylines_cross_coaltitude(pa, pb, z_tol_ft, cuts_a=ca, cuts_b=cb)
        for pa, ca in runs_a
        for pb, cb in runs_b
    )


def count_coaltitude_crossings(
    trajectories: Sequence[Trajectory4D],
    vertical_thresh_ft: float = DEFAULT_VERTICAL_SEP_FT,
    exclude_final_nm: float = 4.5,
    *,
    env: TmaEnvironment | None = None,
) -> int:
    """Count geometric lateral crossings between trajectories with < vertical_thresh_ft sep.

    Excludes each trajectory's final approach axis (``lx >= -exclude_final_nm`` and
    ``|ly| <= 1.0``) by clipping segments at the box boundary (never joining non-adjacent
    vertices), and does not count two paths merely meeting at the clipped final-box entry
    as a crossing.
    """
    n = len(trajectories)
    if n < 2:
        return 0
    runs = [
        _prepare_crossing_runs(
            tr,
            exclude_final_nm,
            runway=env_runway_spec(env, tr.runway) if env is not None else None,
        )
        for tr in trajectories
    ]
    crossings = 0
    for i in range(n):
        if not runs[i]:
            continue
        for j in range(i + 1, n):
            if runs[j] and _runs_cross(runs[i], runs[j], vertical_thresh_ft):
                crossings += 1
    return crossings


def count_crossings_against(
    traj: Trajectory4D,
    others: Sequence[Trajectory4D],
    *,
    vertical_thresh_ft: float = DEFAULT_VERTICAL_SEP_FT,
    exclude_final_nm: float = 4.5,
    env: TmaEnvironment | None = None,
) -> int:
    """Number of ``others`` that ``traj`` crosses co-altitude (same pair test as the full count).

    Summing this over sequential placements (each trajectory against those placed before it)
    equals :func:`count_coaltitude_crossings` of the whole wave.
    """
    mine = _prepare_crossing_runs(
        traj,
        exclude_final_nm,
        runway=env_runway_spec(env, traj.runway) if env is not None else None,
    )
    if not mine:
        return 0
    count = 0
    for other in others:
        runs = _prepare_crossing_runs(
            other,
            exclude_final_nm,
            runway=env_runway_spec(env, other.runway) if env is not None else None,
        )
        if runs and _runs_cross(mine, runs, vertical_thresh_ft):
            count += 1
    return count


def _polylines_cross_coaltitude(
    a: NDArray[np.float64],
    b: NDArray[np.float64],
    z_tol_ft: float,
    *,
    cuts_a: NDArray[np.float64] | None = None,
    cuts_b: NDArray[np.float64] | None = None,
) -> bool:
    """True if any segment pair of ``a`` and ``b`` intersects laterally within ``z_tol_ft``.

    Intersections lying on a clipped end vertex of both polylines (``cuts_a`` / ``cuts_b``)
    are a shared endpoint touch at the final-box entry and are ignored.
    """
    if len(a) < 2 or len(b) < 2:
        return False
    # Bounding box pre-check
    if (
        a[:, 0].max() < b[:, 0].min()
        or b[:, 0].max() < a[:, 0].min()
        or a[:, 1].max() < b[:, 1].min()
        or b[:, 1].max() < a[:, 1].min()
    ):
        return False
    a1, a2 = a[:-1, None, :], a[1:, None, :]  # (na, 1, 3)
    b1, b2 = b[None, :-1, :], b[None, 1:, :]  # (1, nb, 3)
    dax, day = a2[..., 0] - a1[..., 0], a2[..., 1] - a1[..., 1]
    dbx, dby = b2[..., 0] - b1[..., 0], b2[..., 1] - b1[..., 1]
    denom = dax * dby - day * dbx
    rx, ry = b1[..., 0] - a1[..., 0], b1[..., 1] - a1[..., 1]
    ok_d = np.abs(denom) >= 1e-9
    safe = np.where(ok_d, denom, 1.0)
    t = (rx * dby - ry * dbx) / safe
    u = (rx * day - ry * dax) / safe
    hit = ok_d & (t >= -1e-9) & (t <= 1.0 + 1e-9) & (u >= -1e-9) & (u <= 1.0 + 1e-9)
    za = a1[..., 2] + t * (a2[..., 2] - a1[..., 2])
    zb = b1[..., 2] + u * (b2[..., 2] - b1[..., 2])
    hit &= np.abs(za - zb) < z_tol_ft
    if not np.any(hit):
        return False
    if cuts_a is not None and cuts_b is not None and len(cuts_a) and len(cuts_b):
        ia, ib = np.nonzero(hit)
        px = a[ia, 0] + t[ia, ib] * dax[ia, 0]
        py = a[ia, 1] + t[ia, ib] * day[ia, 0]

        def near(cuts: NDArray[np.float64]) -> NDArray[np.bool_]:
            dist = np.hypot(px[:, None] - cuts[None, :, 0], py[:, None] - cuts[None, :, 1])
            return np.any(dist < _CUT_TOL_NM, axis=1)

        return bool(np.any(~(near(cuts_a) & near(cuts_b))))
    return True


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
            trajs,
            vertical_thresh_ft=env.vertical_sep_ft,
            exclude_final_nm=env.faf_gate.min_stabilized_nm + 0.5,
            env=env,
        )
    return float(total)


def wave_occupancy(
    trajectories: Mapping[str, Trajectory4D],
    grid: Grid3D,
    *,
    exclude_final_nm: float | None = None,
    env: TmaEnvironment | None = None,
) -> NDArray[np.float64]:
    """Sum of per-aircraft arc-length occupancy ``drho_b`` over a wave.

    If ``exclude_final_nm`` is provided, omits each trajectory's mandatory stabilized final
    segment (``lx >= -exclude_final_nm`` and ``|ly| <= 1.0``) for upstream corridor reuse
    diagnostics (plan §6 M1). Segments are clipped at the box boundary; no segment is
    invented between non-adjacent vertices.
    """
    out = grid.zeros()
    for tr in trajectories.values():
        if exclude_final_nm is None:
            if len(tr.xyz) >= 2:
                out += grid.occupancy(tr.xyz)
            continue
        rwy = env_runway_spec(env, tr.runway) if env is not None else None
        for pts, _ in _outside_final_runs(tr.xyz, exclude_final_nm, runway=rwy):
            if len(pts) >= 2:
                out += grid.occupancy(pts)
    return out
