"""Strangetide 4D trajectory adapter and EditChain-to-FlightPlan compiler (plan §3.1, §3.3).

Compiles chart-neutral ``EditChain`` objects (``Speed``, ``Vector``, ``Arc`` +
``StabilizedJoin``) into Strangetide ``FlightPlan`` (``IF``/``TF``/``RF`` legs),
runs single or batched C++ thread-pool rollouts via ``simulate_many``, and
caches per-wave nominal baselines and reachable FAF arrival windows.

Token semantics (see also ``inner/grammar.py``):

* ``Speed`` sets one constant descent CAS for the whole rollout, so only
  ``t_start == 0`` is accepted; any other value yields an invalid geometry.
  Station-based activation was evaluated and rejected: a Strangetide leg speed
  window is a crossing constraint whose deceleration is anticipated from the
  start of the rollout (a 10 NM station with ``upper = 220 kt`` slowed the
  aircraft from ``t = 0``), and it cannot express a speed *increase* at all.
* ``Vector`` / ``Arc`` start at ``max(t_start, completion of the previous
  token)`` on a single nominal ground-speed clock; the effective starts are
  reported in ``EditGeometry.token_start_s``.
* The default entry heading depends only on the flight (direction of its
  nominal route's first leg), never on the candidate route being flown.
* The JOIN node sits ``join_lead_nm`` upstream of ``-s_join`` so that
  ``StabilizedJoin.s_join_nm`` is the stabilized length actually flown.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

from mountaincarve._strangetide import load_strangetide, strangetide_source_dir
from mountaincarve.adsb.airports import FT_PER_M, M_PER_NM
from mountaincarve.env import (
    ArrivalFlight,
    ArrivalWave,
    FafGate,
    TmaEnvironment,
    Trajectory4D,
    WindSpec,
)
from mountaincarve.frame import FafFrame
from mountaincarve.inner.grammar import Arc, EditChain, Speed, StabilizedJoin, Vector

G_MPS2 = 9.80665
MAX_BANK_DEG = 25.0


def min_turn_radius_nm(cas_kt: float, alt_ft: float = 8_000.0, bank_deg: float = MAX_BANK_DEG) -> float:
    """Minimum constant-radius turn R_min(CAS) in NM at ``bank_deg`` bank."""
    # Approximate TAS from CAS
    alt_m = max(0.0, min(alt_ft * 0.3048, 11_000.0))
    sigma = (1.0 - 0.0065 * alt_m / 288.15) ** 4.2561
    tas_mps = (cas_kt * M_PER_NM / 3600.0) / math.sqrt(max(sigma, 0.15))
    r_m = (tas_mps * tas_mps) / (G_MPS2 * math.tan(math.radians(bank_deg)))
    return r_m / M_PER_NM


@dataclass(frozen=True)
class WaypointNode:
    """Intermediate 2D waypoint or RF arc segment in the FAF frame (NM)."""

    x_nm: float
    y_nm: float
    kind: str = "TF"  # "IF", "TF", "RF"
    center_x_nm: float | None = None
    center_y_nm: float | None = None
    radius_nm: float | None = None
    turn_left: bool | None = None  # True = CCW/left, False = CW/right
    ident: str = ""


@dataclass(frozen=True)
class EditGeometry:
    """Analytical 2D route and speed schedule derived from an ``EditChain``."""

    nodes: tuple[WaypointNode, ...]
    polyline_xy: NDArray[np.float64]  # dense (m, 2) NM for fast pre-screen / keep-out
    total_length_nm: float
    target_cas_kt: float
    valid: bool = True
    invalid_reason: str = ""
    # Effective start time (s on the nominal clock) of each chain token, in chain order.
    token_start_s: tuple[float, ...] = ()
    # Distance the JOIN node is placed upstream of ``-s_join`` (turn anticipation + buffer).
    join_lead_nm: float = 0.0


JOIN_APPROACH_CAS_KT = 230.0
JOIN_APPROACH_ALT_FT = 4_000.0
JOIN_LEAD_BUFFER_NM = 0.25


def join_lead_nm(intercept_deg: float) -> float:
    """Extra distance upstream of ``-s_join`` at which the JOIN node is placed (NM).

    The fly-by turn onto final starts ``R tan(theta/2)`` before the node and the
    track needs a short settle after it; without this lead that turn eats into the
    stabilized length counted from the FAF.
    """
    r = min_turn_radius_nm(JOIN_APPROACH_CAS_KT, alt_ft=JOIN_APPROACH_ALT_FT)
    return r * math.tan(math.radians(intercept_deg) / 2.0) + JOIN_LEAD_BUFFER_NM


def _sample_arc_xy(
    cx: float, cy: float, r: float, a0: float, sweep_rad: float, step_nm: float = 0.5
) -> NDArray[np.float64]:
    arc_len = abs(sweep_rad) * r
    n = max(4, int(math.ceil(arc_len / step_nm)) + 1)
    angles = np.linspace(a0, a0 + sweep_rad, n)
    return np.column_stack([cx + r * np.cos(angles), cy + r * np.sin(angles)])


def _dedup_close_nodes(nodes: list[WaypointNode], min_sep_nm: float = 0.6) -> list[WaypointNode]:
    """Drop consecutive TF waypoints closer than ``min_sep_nm`` to keep route compiler happy."""
    out: list[WaypointNode] = []
    for nd in nodes:
        if not out:
            out.append(nd)
            continue
        prev = out[-1]
        if nd.kind == "TF" and prev.kind != "RF" and math.hypot(nd.x_nm - prev.x_nm, nd.y_nm - prev.y_nm) < min_sep_nm:
            # Always keep the final FAF node by replacing prev if needed
            if nd.ident == "FAF" and len(out) > 1:
                out[-1] = nd
            continue
        out.append(nd)
    return out


def build_edit_geometry(
    flight: ArrivalFlight,
    chain: EditChain,
    faf_gate: FafGate | None = None,
) -> EditGeometry:
    """Compile ``chain`` into FAF-frame waypoints (IF/TF/RF) and a sampled 2D polyline.

    The nominal direction heads from the entry point toward the intercept anchor
    (or a downwind/base turn point when entering south of the FAF). A ``Vector``
    or ``Arc`` starts at ``max(t_start, completion of the previous token)`` on a
    single nominal ground-speed clock (effective starts in ``token_start_s``).
    ``Speed`` sets one constant descent CAS and is only valid with
    ``t_start == 0``. A deterministic ``StabilizedJoin`` onto
    ``(-s_join, 0) -> (0, 0)`` is always appended; its JOIN node is moved
    ``join_lead_nm`` further upstream so ``s_join`` is the stabilized length flown.
    """
    x0, y0 = flight.entry_x_nm, flight.entry_y_nm
    join: StabilizedJoin = chain.join
    s_join = max(join.s_join_nm, faf_gate.min_stabilized_nm if faf_gate else 4.0)
    lead = join_lead_nm(join.intercept_deg)
    s_node = s_join + lead  # x = -s_node is where the JOIN node sits
    theta = math.radians(join.intercept_deg)
    side = 1.0 if y0 >= 0.0 else -1.0

    # Intercept point upstream of the join point on the aircraft's side
    d_int = 4.5
    ix = -s_node - d_int * math.cos(theta)
    iy = side * d_int * math.sin(theta)

    # Initial reference heading: toward a downwind-base point if entering south of join, else toward I
    if x0 > -s_node - 2.0:
        ref_x = -s_node - d_int - 4.0
        ref_y = side * max(abs(y0) * 0.72, 7.5)
    else:
        ref_x, ref_y = ix, iy

    cur_x, cur_y = x0, y0
    cur_ang = math.atan2(ref_y - cur_y, ref_x - cur_x)
    target_cas = float(flight.entry_cas_kt)
    # Approximate ground speed (NM/s) for translating t_start -> along-track distance
    gs_nm_s = max(0.055, (target_cas * 1.12) / 3600.0)

    nodes: list[WaypointNode] = [WaypointNode(x0, y0, kind="IF", ident="ENTRY")]
    poly_parts: list[NDArray[np.float64]] = [np.array([[x0, y0]], dtype=float)]
    elapsed_t = 0.0
    token_start_s: list[float] = []

    def _invalid(reason: str) -> EditGeometry:
        return EditGeometry(
            nodes=tuple(nodes),
            polyline_xy=np.vstack(poly_parts),
            total_length_nm=0.0,
            target_cas_kt=target_cas,
            valid=False,
            invalid_reason=reason,
            token_start_s=tuple(token_start_s),
            join_lead_nm=lead,
        )

    # Speed is a single constant descent CAS for the rollout (see module docstring), and it also
    # fixes the ground-speed clock used to place every Vector/Arc, so resolve it up front.
    for tok in chain.tokens:
        if isinstance(tok, Speed):
            if tok.t_start != 0.0:
                return _invalid(
                    f"Speed(t_start={tok.t_start:g}) unsupported: Speed is a constant descent CAS "
                    "and must start at t_start=0"
                )
            target_cas = float(np.clip(tok.cas_kt, 185.0, 295.0))
    gs_nm_s = max(0.055, (target_cas * 1.12) / 3600.0)

    for idx, tok in enumerate(chain.tokens):
        if isinstance(tok, Speed):
            token_start_s.append(0.0)
            continue

        # Fly the current heading until max(t_start, previous token completion)
        dt = max(0.0, tok.t_start - elapsed_t)
        dist_adv = dt * gs_nm_s
        dist_to_ref = math.hypot(ref_x - cur_x, ref_y - cur_y)
        if dist_adv > max(0.0, dist_to_ref - 2.0) + 1e-9 and dist_adv > 1.0:
            return _invalid(
                f"token {idx} t_start={tok.t_start:g}s is beyond the reference leg "
                f"({dist_adv:.1f} NM needed, {max(0.0, dist_to_ref - 2.0):.1f} NM available)"
            )
        if dist_adv > 0.05:
            cur_x += dist_adv * math.cos(cur_ang)
            cur_y += dist_adv * math.sin(cur_ang)
            nodes.append(WaypointNode(cur_x, cur_y, kind="TF", ident=f"PRE{idx}"))
            poly_parts.append(np.array([[cur_x, cur_y]], dtype=float))
            elapsed_t += dt
        token_start_s.append(elapsed_t)

        if isinstance(tok, Vector):
            # +delta_hdg_deg = turn left (+CCW in FAF frame)
            new_ang = cur_ang + math.radians(tok.delta_hdg_deg)
            nx = cur_x + tok.dist_nm * math.cos(new_ang)
            ny = cur_y + tok.dist_nm * math.sin(new_ang)
            nodes.append(WaypointNode(nx, ny, kind="TF", ident=f"VEC{idx}"))
            poly_parts.append(np.array([[nx, ny]], dtype=float))
            cur_x, cur_y = nx, ny
            cur_ang = new_ang
            elapsed_t += tok.dist_nm / gs_nm_s
        elif isinstance(tok, Arc):
            r_min = min_turn_radius_nm(target_cas, alt_ft=min(flight.entry_alt_ft, 10_000.0))
            if tok.radius_nm < r_min * 0.95 or abs(tok.sweep_deg) < 5.0 or abs(tok.sweep_deg) > 175.0:
                return _invalid(
                    f"ARC radius {tok.radius_nm:.2f} < R_min {r_min:.2f} or invalid sweep"
                )
            # Ensure a short tangent entry TF leg exists before RF
            if len(nodes) == 1:
                step_in = 2.0
                cur_x += step_in * math.cos(cur_ang)
                cur_y += step_in * math.sin(cur_ang)
                nodes.append(WaypointNode(cur_x, cur_y, kind="TF", ident=f"ARCI{idx}"))
                poly_parts.append(np.array([[cur_x, cur_y]], dtype=float))
                elapsed_t += step_in / gs_nm_s

            turn_left = tok.sweep_deg > 0.0
            perp = cur_ang + (math.pi / 2.0 if turn_left else -math.pi / 2.0)
            cx = cur_x + tok.radius_nm * math.cos(perp)
            cy = cur_y + tok.radius_nm * math.sin(perp)
            a0 = math.atan2(cur_y - cy, cur_x - cx)
            sweep_rad = math.radians(tok.sweep_deg)
            a1 = a0 + sweep_rad
            nx = cx + tok.radius_nm * math.cos(a1)
            ny = cy + tok.radius_nm * math.sin(a1)
            nodes.append(
                WaypointNode(
                    nx,
                    ny,
                    kind="RF",
                    center_x_nm=cx,
                    center_y_nm=cy,
                    radius_nm=tok.radius_nm,
                    turn_left=turn_left,
                    ident=f"ARC{idx}",
                )
            )
            arc_pts = _sample_arc_xy(cx, cy, tok.radius_nm, a0, sweep_rad)
            poly_parts.append(arc_pts[1:])
            cur_x, cur_y = nx, ny
            cur_ang = cur_ang + sweep_rad
            elapsed_t += (abs(sweep_rad) * tok.radius_nm) / gs_nm_s
            # Add short tangent exit TF waypoint so Strangetide RF exit is tangent
            step_out = 2.0
            ex = cur_x + step_out * math.cos(cur_ang)
            ey = cur_y + step_out * math.sin(cur_ang)
            nodes.append(WaypointNode(ex, ey, kind="TF", ident=f"ARCO{idx}"))
            poly_parts.append(np.array([[ex, ey]], dtype=float))
            cur_x, cur_y = ex, ey
            elapsed_t += step_out / gs_nm_s

    # Recompute side from current position for clean join
    join_side = 1.0 if cur_y >= 0.0 else -1.0
    ix = -s_node - d_int * math.cos(theta)
    iy = join_side * d_int * math.sin(theta)

    # If still downstream of the intercept point, add a smooth downwind/base turn waypoint
    if cur_x > ix + 1.5:
        bx = min(ix - 3.5, -s_node - 7.5)
        by = join_side * max(abs(cur_y) * 0.65, 6.5)
        if math.hypot(bx - cur_x, by - cur_y) > 2.0:
            nodes.append(WaypointNode(bx, by, kind="TF", ident="BASE"))
            poly_parts.append(np.array([[bx, by]], dtype=float))
            cur_x, cur_y = bx, by

    # Intercept -> Join -> FAF (stabilized final along -x)
    if math.hypot(ix - cur_x, iy - cur_y) > 1.5:
        nodes.append(WaypointNode(ix, iy, kind="TF", ident="INTC"))
        poly_parts.append(np.array([[ix, iy]], dtype=float))
    nodes.append(WaypointNode(-s_node, 0.0, kind="TF", ident="JOIN"))
    poly_parts.append(np.array([[-s_node, 0.0]], dtype=float))
    nodes.append(WaypointNode(0.0, 0.0, kind="TF", ident="FAF"))
    poly_parts.append(np.array([[0.0, 0.0]], dtype=float))

    nodes = _dedup_close_nodes(nodes)
    poly = np.vstack(poly_parts)
    seg = np.diff(poly, axis=0)
    total_len = float(np.sum(np.hypot(seg[:, 0], seg[:, 1])))
    return EditGeometry(
        nodes=tuple(nodes),
        polyline_xy=poly,
        total_length_nm=total_len,
        target_cas_kt=target_cas,
        valid=True,
        token_start_s=tuple(token_start_s),
        join_lead_nm=lead,
    )


def nodes_to_flight_plan(
    nodes: Sequence[WaypointNode],
    frame: FafFrame,
    plan_id: str = "mc_plan",
) -> object:
    """Convert FAF-frame ``WaypointNode`` sequence to a ``strangetide.FlightPlan``."""
    st = load_strangetide()
    fp = st.FlightPlan()
    fp.id = plan_id
    legs = []
    for i, nd in enumerate(nodes):
        leg = st.PlanLeg()
        lat, lon = frame.to_latlon(nd.x_nm, nd.y_nm)
        leg.fix = st.LatLon(lat, lon)
        leg.fix_ident = nd.ident or f"WP{i}"
        if i == 0 or nd.kind == "IF":
            leg.type = st.LegType.IF
        elif nd.kind == "RF" and nd.center_x_nm is not None and nd.center_y_nm is not None:
            leg.type = st.LegType.RF
            clat, clon = frame.to_latlon(nd.center_x_nm, nd.center_y_nm)
            leg.arc_center = st.LatLon(clat, clon)
            leg.arc_center_ident = f"C{i}"
            leg.arc_radius = float(nd.radius_nm or 3.0) * M_PER_NM
            leg.turn = st.TurnDirection.Left if nd.turn_left else st.TurnDirection.Right
        else:
            leg.type = st.LegType.TF
        legs.append(leg)
    fp.legs = legs
    return fp


@dataclass(frozen=True)
class NominalFlightInfo:
    """Cached baseline nominal trajectory and reachable FAF arrival window (plan §3.3 step 1)."""

    flight_id: str
    nominal_traj: Trajectory4D
    t_nom_s: float
    t_min_s: float
    t_max_s: float


DEFAULT_OUTPUT_DT_S = 2.0


class StrangetideSimulator:
    """Fast programmatic wrapper over Strangetide ``compile_plan`` + ``simulate_many``."""

    def __init__(self, env: TmaEnvironment, *, output_dt_s: float = DEFAULT_OUTPUT_DT_S) -> None:
        """``output_dt_s`` is the rollout output sampling (s); events are always sampled too."""
        if output_dt_s <= 0.0:
            raise ValueError("output_dt_s must be positive")
        self.env = env
        self.output_dt_s = float(output_dt_s)
        self._st = load_strangetide()
        self._settings = self._st.SimSettings()
        self._settings.sample_interval = self.output_dt_s
        self._entry_heading_cache: dict[ArrivalFlight, float] = {}
        base_scenario_path = strangetide_source_dir() / "data" / "scenarios" / "partial_descent.json"
        if not base_scenario_path.is_file():
            raise FileNotFoundError(f"Missing Strangetide base scenario: {base_scenario_path}")
        self._base_scenario = self._st.load_scenario(str(base_scenario_path))
        self._nominal_cache: dict[tuple[str, str], NominalFlightInfo] = {}
        self._weather_cache: dict[WindSpec, object] = {}

    def _weather_for(self, wind: WindSpec) -> object:
        if wind in self._weather_cache:
            return self._weather_cache[wind]
        st = self._st
        layers = [
            st.wind_from(0.0, wind.from_deg, wind.speed_kt * st.units.kt),
            st.wind_from(
                wind.upper_alt_ft * st.units.ft,
                wind.upper_from_deg if wind.upper_from_deg is not None else wind.from_deg,
                (wind.upper_speed_kt if wind.upper_speed_kt is not None else wind.speed_kt * 1.4)
                * st.units.kt,
            ),
        ]
        w = st.make_layered_weather(
            msl_pressure=1013.25 * st.units.hpa,
            isa_deviation=0.0,
            profile=layers,
        )
        self._weather_cache[wind] = w
        return w

    def entry_heading_deg(self, flight: ArrivalFlight) -> float:
        """Initial true heading: ``flight.entry_heading_deg`` or the nominal route's first leg.

        Depends only on the flight (and env), never on the candidate route flown.
        """
        if flight.entry_heading_deg is not None:
            return float(flight.entry_heading_deg)
        cached = self._entry_heading_cache.get(flight)
        if cached is None:
            nodes = build_edit_geometry(flight, EditChain(), self.env.faf_gate).nodes
            if len(nodes) >= 2:
                ang = math.atan2(nodes[1].y_nm - nodes[0].y_nm, nodes[1].x_nm - nodes[0].x_nm)
                cached = float(self.env.frame.faf_angle_to_true_heading(ang))
            else:
                cached = float(self.env.frame.runway_heading_deg)
            self._entry_heading_cache[flight] = cached
        return cached

    def _build_job(
        self,
        flight: ArrivalFlight,
        nodes: Sequence[WaypointNode],
        target_cas_kt: float,
        wind: WindSpec,
    ) -> tuple[object, object, object] | None:
        st = self._st
        fp = nodes_to_flight_plan(nodes, self.env.frame, plan_id=flight.flight_id)
        route, _diags = st.compile_plan(fp, raise_on_error=False)
        if route is None:
            return None

        prob = self._base_scenario.problem.copy()
        prob.route = route
        prob.weather = self._weather_for(wind)

        lat0, lon0 = self.env.frame.to_latlon(flight.entry_x_nm, flight.entry_y_nm)
        prob.initial.position = st.LatLon(lat0, lon0)
        prob.initial.altitude = flight.entry_alt_ft * st.units.ft
        prob.initial.speed = flight.entry_cas_kt * st.units.kt
        prob.initial.heading_deg = self.entry_heading_deg(flight)

        gate = self.env.faf_gate
        prob.gate.leg_index = len(nodes) - 1
        aw = st.AltitudeWindow()
        aw.lower = gate.alt_min_ft * st.units.ft
        aw.upper = gate.alt_max_ft * st.units.ft
        prob.gate.altitude = aw
        sw = st.SpeedWindow()
        sw.lower = gate.cas_min_kt * st.units.kt
        sw.upper = gate.cas_max_kt * st.units.kt
        prob.gate.speed = sw
        prob.gate.gear_down = False
        prob.gate.min_flap_detent = 0

        prof = self._base_scenario.baseline.copy()
        prof.descent_cas = float(np.clip(target_cas_kt, 185.0, 295.0)) * st.units.kt
        prof.approach_ias = float(0.5 * (gate.cas_min_kt + gate.cas_max_kt)) * st.units.kt
        prof.cruise_pressure_altitude = max(flight.entry_alt_ft, 10_000.0) * st.units.ft
        prof.automatic_speedbrake = True
        return (prob, prof, self._settings)

    def _to_trajectory4d(
        self,
        flight: ArrivalFlight,
        st_traj: object,
        n_tokens: int,
        *,
        off_chart: bool = False,
    ) -> Trajectory4D:
        t_raw = np.asarray(st_traj.t, dtype=float)
        if t_raw.size < 2:
            return Trajectory4D(
                flight_id=flight.flight_id,
                t_s=np.array([flight.entry_time_s], dtype=float),
                xyz=np.array([[flight.entry_x_nm, flight.entry_y_nm, flight.entry_alt_ft]], dtype=float),
                cas_kt=np.array([flight.entry_cas_kt], dtype=float),
                fuel_kg=0.0,
                faf_time_s=math.inf,
                n_tokens=n_tokens,
                strangetide_feasible=False,
                reached_gate=False,
                all_met=False,
                status_detail=str(getattr(st_traj, "status_detail", "empty trajectory")),
                off_chart=off_chart,
            )
        t_s = flight.entry_time_s + (t_raw - t_raw[0])
        xs, ys = self.env.frame.to_faf_many(st_traj.lat_deg, st_traj.lon_deg)
        zs = np.asarray(st_traj.h_msl, dtype=float) * FT_PER_M
        cas_kt = np.asarray(st_traj.cas, dtype=float) / self._st.units.kt
        xyz = np.column_stack([xs, ys, zs])
        return Trajectory4D(
            flight_id=flight.flight_id,
            t_s=t_s,
            xyz=xyz,
            cas_kt=cas_kt,
            fuel_kg=float(st_traj.fuel_used),
            faf_time_s=float(t_s[-1]),
            n_tokens=n_tokens,
            strangetide_feasible=bool(st_traj.feasible),
            reached_gate=bool(st_traj.reached_gate),
            all_met=bool(st_traj.all_met),
            status_detail=str(st_traj.status_detail),
            off_chart=off_chart,
        )

    def simulate_nodes_batch(
        self,
        specs: Sequence[tuple[ArrivalFlight, Sequence[WaypointNode], float, WindSpec, int, bool]],
    ) -> list[Trajectory4D]:
        """Simulate a batch of ``(flight, nodes, target_cas_kt, wind, n_tokens, off_chart)``."""
        jobs: list[tuple[object, object, object]] = []
        job_indices: list[int] = []
        results: list[Trajectory4D | None] = [None] * len(specs)

        for idx, (flight, nodes, cas_kt, wind, n_tok, off_chart) in enumerate(specs):
            job = self._build_job(flight, nodes, cas_kt, wind)
            if job is None:
                results[idx] = Trajectory4D(
                    flight_id=flight.flight_id,
                    t_s=np.array([flight.entry_time_s], dtype=float),
                    xyz=np.array([[flight.entry_x_nm, flight.entry_y_nm, flight.entry_alt_ft]], dtype=float),
                    cas_kt=np.array([flight.entry_cas_kt], dtype=float),
                    fuel_kg=0.0,
                    faf_time_s=math.inf,
                    n_tokens=n_tok,
                    strangetide_feasible=False,
                    reached_gate=False,
                    all_met=False,
                    status_detail="compile_plan failed",
                    off_chart=off_chart,
                )
            else:
                jobs.append(job)
                job_indices.append(idx)

        if jobs:
            st_trajs = self._st.simulate_many(jobs)
            for job_i, st_tr in zip(job_indices, st_trajs, strict=True):
                flight, _nodes, _cas, _wind, n_tok, off_chart = specs[job_i]
                results[job_i] = self._to_trajectory4d(flight, st_tr, n_tok, off_chart=off_chart)

        return [r for r in results if r is not None]

    def simulate_chains_batch(
        self,
        flight: ArrivalFlight,
        chains: Sequence[EditChain],
        wind: WindSpec,
        *,
        off_chart: bool = False,
    ) -> list[Trajectory4D]:
        """Compile and batch-simulate multiple ``EditChain`` candidates for one flight."""
        specs: list[tuple[ArrivalFlight, Sequence[WaypointNode], float, WindSpec, int, bool]] = []
        valid_indices: list[int] = []
        out: list[Trajectory4D | None] = [None] * len(chains)
        for i, ch in enumerate(chains):
            geom = build_edit_geometry(flight, ch, self.env.faf_gate)
            if not geom.valid:
                out[i] = Trajectory4D(
                    flight_id=flight.flight_id,
                    t_s=np.array([flight.entry_time_s], dtype=float),
                    xyz=np.array([[flight.entry_x_nm, flight.entry_y_nm, flight.entry_alt_ft]], dtype=float),
                    cas_kt=np.array([flight.entry_cas_kt], dtype=float),
                    fuel_kg=0.0,
                    faf_time_s=math.inf,
                    n_tokens=ch.n_tokens,
                    strangetide_feasible=False,
                    reached_gate=False,
                    all_met=False,
                    status_detail=geom.invalid_reason,
                    off_chart=off_chart,
                )
            else:
                specs.append((flight, geom.nodes, geom.target_cas_kt, wind, ch.n_tokens, off_chart))
                valid_indices.append(i)
        if specs:
            sim_res = self.simulate_nodes_batch(specs)
            for idx, tr in zip(valid_indices, sim_res, strict=True):
                out[idx] = tr
        return [r for r in out if r is not None]

    def get_wave_nominals(self, wave: ArrivalWave) -> dict[str, NominalFlightInfo]:
        """Cached baseline nominal trajectories and reachable windows for every flight in ``wave``."""
        missing = [f for f in wave.flights if (wave.wave_id, f.flight_id) not in self._nominal_cache]
        if missing:
            # Batch simulate nominal + fast + slow/delayed probes for all missing flights at once
            specs = []
            for f in missing:
                nom_ch = EditChain()
                fast_ch = EditChain(tokens=(Speed(0.0, min(290.0, f.entry_cas_kt + 30.0)),))
                slow_ch = EditChain(
                    tokens=(
                        Speed(0.0, max(195.0, f.entry_cas_kt - 30.0)),
                        Vector(30.0, -60.0 if f.entry_y_nm < 0 else 60.0, 14.0),
                    ),
                    join=StabilizedJoin(s_join_nm=10.0, intercept_deg=30.0),
                )
                for ch in (nom_ch, fast_ch, slow_ch):
                    geom = build_edit_geometry(f, ch, self.env.faf_gate)
                    specs.append((f, geom.nodes, geom.target_cas_kt, wave.wind, ch.n_tokens, False))
            trajs = self.simulate_nodes_batch(specs)
            for i, f in enumerate(missing):
                t_nom_tr, t_fast_tr, t_slow_tr = trajs[3 * i], trajs[3 * i + 1], trajs[3 * i + 2]
                t_nom = t_nom_tr.faf_time_s if math.isfinite(t_nom_tr.faf_time_s) else f.entry_time_s + 600.0
                t_min = min(t_nom, t_fast_tr.faf_time_s) if math.isfinite(t_fast_tr.faf_time_s) else t_nom - 45.0
                t_max = max(t_nom + 450.0, t_slow_tr.faf_time_s + 180.0) if math.isfinite(t_slow_tr.faf_time_s) else t_nom + 480.0
                self._nominal_cache[(wave.wave_id, f.flight_id)] = NominalFlightInfo(
                    flight_id=f.flight_id,
                    nominal_traj=t_nom_tr,
                    t_nom_s=t_nom,
                    t_min_s=t_min,
                    t_max_s=t_max,
                )
        return {f.flight_id: self._nominal_cache[(wave.wave_id, f.flight_id)] for f in wave.flights}
