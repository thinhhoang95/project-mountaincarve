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
* A tangent constant-radius turn ends on the requested stabilized final.
"""

from __future__ import annotations

import math
from collections import OrderedDict
from collections.abc import Sequence
from dataclasses import dataclass, replace
from functools import lru_cache

import numpy as np
from numpy.typing import NDArray

from mountaincarve._strangetide import load_strangetide, strangetide_source_dir
from mountaincarve.adsb.airports import FT_PER_M, M_PER_NM
from mountaincarve.env import (
    ArrivalFlight,
    ArrivalWave,
    FafGate,
    RunwaySpec,
    TmaEnvironment,
    Trajectory4D,
    WindSpec,
    check_trajectory_against_scheduled,
)
from mountaincarve.frame import FafFrame
from mountaincarve.inner.grammar import Arc, Dogleg, EditChain, Fix, Speed, StabilizedJoin, Vector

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
    alt_min_ft: float | None = None
    alt_max_ft: float | None = None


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


def _sample_arc_xy(
    cx: float, cy: float, r: float, a0: float, sweep_rad: float, step_nm: float = 0.5
) -> NDArray[np.float64]:
    arc_len = abs(sweep_rad) * r
    n = max(4, int(math.ceil(arc_len / step_nm)) + 1)
    angles = np.linspace(a0, a0 + sweep_rad, n)
    return np.column_stack([cx + r * np.cos(angles), cy + r * np.sin(angles)])


def _node_to_global(nd: WaypointNode, runway: RunwaySpec) -> WaypointNode:
    gx, gy = runway.to_global(nd.x_nm, nd.y_nm)
    if nd.center_x_nm is not None and nd.center_y_nm is not None:
        gcx, gcy = runway.to_global(nd.center_x_nm, nd.center_y_nm)
    else:
        gcx, gcy = nd.center_x_nm, nd.center_y_nm
    return replace(nd, x_nm=gx, y_nm=gy, center_x_nm=gcx, center_y_nm=gcy)


def tangent_final(
    x: float, y: float, s_join: float, radius: float, runway: RunwaySpec | None = None
) -> list[WaypointNode]:
    """Shortest forward straight + circular arc to final with free initial heading.

    Both circle centers are normal to the inbound course at JOIN. Each external
    tangent has one direction compatible with forward flight on its circle.
    A point inside one circle can still use the other. The tangent crosses the
    extended final with zero heading error for either allowed intercept limit.
    When ``runway`` is provided, geometry is computed in local runway coordinates
    and transformed back to the shared TMA frame.
    """
    use_local = runway is not None and not runway.is_identity
    lx, ly = runway.to_local(x, y) if use_local and runway is not None else (x, y)
    paths = []
    for side in (-1, 1):
        cx, cy = -s_join, side * radius
        dx, dy = lx - cx, ly - cy
        dist = math.hypot(dx, dy)
        if dist < radius - 1e-10:
            continue
        a0 = math.atan2(dy, dx) + side * math.acos(min(1.0, radius / dist))
        sweep = (side * (-side * math.pi / 2 - a0)) % math.tau
        if math.tau - sweep < 1e-10:
            sweep = 0.0
        straight = math.sqrt(max(0.0, dist * dist - radius * radius))
        paths.append((straight + radius * sweep, side, cy, a0, sweep, straight))
    _, side, cy, a0, sweep, straight = min(paths)
    nodes = []
    if straight > 1e-7:
        nodes.append(WaypointNode(-s_join + radius * math.cos(a0),
                                  cy + radius * math.sin(a0), ident="TAN" if sweep else "JOIN"))
    # Strangetide takes the short oriented RF arc between fixes.
    count = math.ceil(sweep / math.radians(150))
    for i in range(1, count + 1):
        a = a0 + side * sweep * i / count
        last = i == count
        nodes.append(WaypointNode(-s_join if last else -s_join + radius * math.cos(a),
                                  0.0 if last else cy + radius * math.sin(a),
                                  "RF", -s_join, cy, radius, side > 0,
                                  "JOIN" if last else f"RFJ{i}"))
    nodes.append(WaypointNode(0.0, 0.0, ident="FAF"))
    if use_local and runway is not None:
        return [_node_to_global(nd, runway) for nd in nodes]
    return nodes


def leg_heading(prev: WaypointNode, end: WaypointNode, *, at_end: bool = False) -> float:
    """Tangent to a leg in the FAF frame, including a pure RF first leg."""
    if end.kind == "RF":
        point = end if at_end else prev
        a = math.atan2(point.y_nm - end.center_y_nm, point.x_nm - end.center_x_nm)
        return a + (math.pi / 2 if end.turn_left else -math.pi / 2)
    return math.atan2(end.y_nm - prev.y_nm, end.x_nm - prev.x_nm)


def nodes_polyline(nodes: Sequence[WaypointNode]) -> NDArray[np.float64]:
    parts = [np.array([[nodes[0].x_nm, nodes[0].y_nm]])]
    for prev, end in zip(nodes, nodes[1:]):
        if end.kind == "RF":
            cx, cy = end.center_x_nm, end.center_y_nm
            a0 = math.atan2(prev.y_nm - cy, prev.x_nm - cx)
            a1 = math.atan2(end.y_nm - cy, end.x_nm - cx)
            side = 1 if end.turn_left else -1
            sweep = side * ((side * (a1 - a0)) % math.tau)
            parts.append(_sample_arc_xy(cx, cy, end.radius_nm, a0, sweep)[1:])
        else:
            parts.append(np.array([[end.x_nm, end.y_nm]]))
    return np.vstack(parts)


@dataclass(frozen=True)
class ApproachAxis:
    x: float
    y: float
    heading: float
    length: float

    def waypoint(self, point: Dogleg, ident: str = "") -> WaypointNode:
        c, s = math.cos(self.heading), math.sin(self.heading)
        along = point.s * self.length
        return WaypointNode(self.x + along*c - point.d_nm*s,
                            self.y + along*s + point.d_nm*c, ident=ident)

    def coordinates(self, x: float, y: float) -> tuple[float, float]:
        dx, dy = x - self.x, y - self.y
        c, s = math.cos(self.heading), math.sin(self.heading)
        return (dx*c + dy*s) / self.length, -dx*s + dy*c


@lru_cache(maxsize=1024)
def approach_axis(
    flight: ArrivalFlight, s_join: float = 4.0, runway: RunwaySpec | None = None
) -> ApproachAxis:
    """Editable straight portion of the flyable base up to its tangent intercept."""
    x, y = flight.entry_x_nm, flight.entry_y_nm
    radius = min_turn_radius_nm(flight.entry_cas_kt, flight.entry_alt_ft)
    end = tangent_final(x, y, s_join, radius, runway=runway)[0]
    heading = leg_heading(WaypointNode(x, y), end)
    length = math.hypot(end.x_nm - x, end.y_nm - y) if end.kind == "TF" else 0.0
    return ApproachAxis(x, y, heading, length)


def leg_length_nm(start: WaypointNode, end: WaypointNode) -> float:
    if end.kind != "RF":
        return math.hypot(end.x_nm-start.x_nm, end.y_nm-start.y_nm)
    side = 1 if end.turn_left else -1
    a = leg_heading(start, end)
    b = leg_heading(start, end, at_end=True)
    return end.radius_nm * ((side * (b-a)) % math.tau)


def _arc_end(start: WaypointNode, heading: float, radius: float,
             sweep: float, ident: str) -> WaypointNode:
    side = math.copysign(1, sweep)
    cx = start.x_nm - side * radius * math.sin(heading)
    cy = start.y_nm + side * radius * math.cos(heading)
    return WaypointNode(cx + side*radius*math.sin(heading+sweep),
                        cy - side*radius*math.cos(heading+sweep),
                        "RF", cx, cy, radius, side > 0, ident)


def _departure(start: WaypointNode, heading: float, target: WaypointNode,
               radius: float) -> list[WaypointNode]:
    """Shortest arc + tangent to the next waypoint from a fixed initial heading."""
    if abs(math.remainder(leg_heading(start, target) - heading, math.tau)) < 1e-7:
        return []
    paths = []
    for side in (-1, 1):
        cx = start.x_nm - side*radius*math.sin(heading)
        cy = start.y_nm + side*radius*math.cos(heading)
        dx, dy = target.x_nm - cx, target.y_nm - cy
        dist = math.hypot(dx, dy)
        if dist <= radius:
            continue
        angle = math.atan2(dy, dx) - side*math.acos(radius/dist)
        sweep = (side * (angle - heading + side*math.pi/2)) % math.tau
        paths.append((math.sqrt(dist*dist-radius*radius)+radius*sweep, side*sweep))
    if not paths:
        raise ValueError("waypoint is inside the departure turn circles")
    sweep = min(paths)[1]
    parts = max(1, math.ceil(abs(sweep)/math.radians(150)))
    out = []
    for i in range(parts):
        out.append(_arc_end(out[-1] if out else start, heading+i*sweep/parts,
                            radius, sweep/parts, f"OUT{i}"))
    return out


def filleted_approach(
    start: WaypointNode,
    corners: Sequence[WaypointNode],
    s_join: float,
    radius: float,
    initial_heading: float | None = None,
    runway: RunwaySpec | None = None,
) -> list[WaypointNode]:
    """Compile offset vertices to tangent TF/RF legs and the shortest tangent final."""
    last = corners[-1] if corners else start
    tail = tangent_final(last.x_nm, last.y_nm, s_join, radius, runway=runway)
    out = [start]
    if corners and initial_heading is not None:
        out.extend(_departure(start, initial_heading, corners[0], radius))
    for i, corner in enumerate(corners):
        prev = out[-1]
        nxt = corners[i+1] if i+1 < len(corners) else tail[0]
        inbound, outbound = leg_heading(prev, corner), leg_heading(corner, nxt)
        turn = math.remainder(outbound-inbound, math.tau)
        if abs(turn) < 1e-7:
            continue
        cut = radius * math.tan(abs(turn)/2)
        if cut >= min(leg_length_nm(prev, corner), math.hypot(nxt.x_nm-corner.x_nm,
                                                             nxt.y_nm-corner.y_nm)) - 1e-7:
            raise ValueError("adjacent tangent turns overlap")
        enter = WaypointNode(corner.x_nm-cut*math.cos(inbound),
                             corner.y_nm-cut*math.sin(inbound), ident=corner.ident+"IN")
        parts = math.ceil(abs(turn) / math.radians(150))
        out.append(enter)
        for k in range(parts):
            out.append(_arc_end(out[-1], inbound+k*turn/parts, radius, turn/parts, corner.ident))
    return out + tail


def _advance(nodes: list[WaypointNode], distance: float) -> tuple[list[WaypointNode], float]:
    """Fly the actual edited TF/RF prefix up to a tactical activation station."""
    out = [nodes[0]]
    for end in nodes[1:]:
        if end.ident == "FAF":
            break
        start = out[-1]
        length = leg_length_nm(start, end)
        heading = leg_heading(start, end)
        if distance <= length + 1e-9:
            if distance >= length - 1e-9:
                return [*out, end], leg_heading(start, end, at_end=True)
            if distance > 1e-8:
                if end.kind == "RF":
                    sweep = (1 if end.turn_left else -1) * distance / end.radius_nm
                    out.append(_arc_end(start, heading, end.radius_nm, sweep, end.ident))
                    heading += sweep
                else:
                    out.append(WaypointNode(start.x_nm+distance*math.cos(heading),
                                            start.y_nm+distance*math.sin(heading), ident="PRE"))
            return out, heading
        out.append(end)
        distance -= length
    if distance <= 1e-8:
        hdg = leg_heading(out[-2], out[-1], at_end=True) if len(out) >= 2 else 0.0
        return out, hdg
    raise ValueError("t_start is beyond the editable approach")


@lru_cache(maxsize=8192)
def build_edit_geometry(
    flight: ArrivalFlight,
    chain: EditChain,
    faf_gate: FafGate | None = None,
    runway: RunwaySpec | None = None,
) -> EditGeometry:
    """Build structural RF fillets, activate tactical edits on that route, then rejoin final."""
    gate = faf_gate if faf_gate is not None else (runway.faf_gate if runway is not None else None)
    min_stab = gate.min_stabilized_nm if gate else 4.0
    s_join = max(chain.join.s_join_nm, min_stab)
    axis = approach_axis(flight, s_join, runway=runway)
    start = WaypointNode(axis.x, axis.y, "IF", ident="ENTRY")
    flown = [start]
    cas = flight.entry_cas_kt
    times = []
    try:
        for tok in chain.tokens:
            if isinstance(tok, Speed):
                if tok.t_start != 0:
                    raise ValueError("Speed must start at t_start=0")
                cas = float(np.clip(tok.cas_kt, 185, 295))
        gs = max(0.055, cas * 1.12 / 3600)
        radius = min_turn_radius_nm(max(flight.entry_cas_kt, cas), flight.entry_alt_ft)
        corners = [
            WaypointNode(pt.x_nm, pt.y_nm, ident=f"F{i}")
            if isinstance(pt, Fix)
            else axis.waypoint(pt, f"D{i}")
            for i, pt in enumerate(chain.structural)
        ]
        heading = approach_axis(flight, min_stab, runway=runway).heading
        route = filleted_approach(start, corners, s_join, radius, heading, runway=runway)
        elapsed = 0.0
        for i, tok in enumerate(chain.tokens):
            if isinstance(tok, Speed):
                times.append(0.0)
                continue
            dt = max(0.0, tok.t_start - elapsed)
            prefix, heading = _advance(route, dt * gs)
            flown.extend(prefix[1:])
            passed = {n.ident.removesuffix("IN") for n in prefix}
            corners = [c for c in corners if c.ident not in passed]
            elapsed += dt
            times.append(elapsed)
            here = flown[-1]
            if isinstance(tok, Vector):
                heading += math.radians(tok.delta_hdg_deg)
                flown.append(WaypointNode(here.x_nm+tok.dist_nm*math.cos(heading),
                                          here.y_nm+tok.dist_nm*math.sin(heading), ident=f"VEC{i}"))
                elapsed += tok.dist_nm / gs
            else:
                if tok.radius_nm < min_turn_radius_nm(cas, flight.entry_alt_ft) or not 5 <= abs(tok.sweep_deg) <= 175:
                    raise ValueError("ARC radius below R_min or invalid sweep")
                sweep = math.radians(tok.sweep_deg)
                flown.append(_arc_end(here, heading, tok.radius_nm, sweep, f"ARC{i}"))
                heading += sweep
                elapsed += abs(sweep)*tok.radius_nm / gs
                # A straight tangent exit keeps the subsequent TF connection flyable.
                flown.append(WaypointNode(flown[-1].x_nm + tok.radius_nm*math.cos(heading),
                                          flown[-1].y_nm + tok.radius_nm*math.sin(heading), ident=f"EXIT{i}"))
                elapsed += tok.radius_nm / gs
            route = filleted_approach(flown[-1], corners, s_join, radius, heading, runway=runway)
        nodes = tuple(flown + route[1:])
    except ValueError as exc:
        return EditGeometry(tuple(flown), nodes_polyline(flown), 0.0, cas, False, str(exc), tuple(times))
    length = sum(leg_length_nm(a, b) for a,b in zip(nodes, nodes[1:]))
    return EditGeometry(nodes, nodes_polyline(nodes), length, cas, token_start_s=tuple(times))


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
        if nd.alt_min_ft is not None or nd.alt_max_ft is not None:
            aw = st.AltitudeWindow()
            if nd.alt_min_ft is not None:
                aw.lower = float(nd.alt_min_ft) * st.units.ft
            if nd.alt_max_ft is not None:
                aw.upper = float(nd.alt_max_ft) * st.units.ft
            leg.altitude = aw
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
    reference_chain: EditChain = EditChain()
    # Independently flyable samples of (descent CAS, analytical length, transit seconds).
    timing_samples: tuple[tuple[float, float, float], ...] = ()

    @property
    def t_ref_s(self) -> float:
        """Wave-relative FAF time of the cached flyable operational reference."""
        return self.t_nom_s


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
        self._nominal_cache: dict[tuple[WindSpec, ArrivalFlight], NominalFlightInfo] = {}
        self._chain_cache: OrderedDict[tuple, Trajectory4D] = OrderedDict()
        self._nodes_cache: OrderedDict[tuple, Trajectory4D] = OrderedDict()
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
            rwy = self.env.runway_spec(flight.runway)
            nodes = build_edit_geometry(flight, EditChain(), rwy.faf_gate, runway=rwy).nodes
            if len(nodes) >= 2:
                ang = leg_heading(nodes[0], nodes[1])
                cached = float(self.env.frame.faf_angle_to_true_heading(ang))
            else:
                cached = float(self.env.frame.faf_angle_to_true_heading(rwy.course_rad))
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

        gate = self.env.runway_spec(flight.runway).faf_gate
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
        descent_cas_kt = float(np.clip(target_cas_kt, 185.0, 295.0))
        prof.descent_cas = descent_cas_kt * st.units.kt
        prof.approach_ias = float(0.5 * (gate.cas_min_kt + gate.cas_max_kt)) * st.units.kt
        # Keep cruise altitude at entry altitude so arrivals never climb above their
        # TMA entry, and cap cruise_mach / climb_cas to match target CAS so level
        # segments near 10,000 ft never accelerate into the 250 kt speed-limit floor.
        prof.cruise_pressure_altitude = float(flight.entry_alt_ft) * st.units.ft
        alt_m = max(0.0, min(float(flight.entry_alt_ft) * 0.3048, 11_000.0))
        t_k = max(216.65, 288.15 - 0.0065 * alt_m)
        a_mps = math.sqrt(1.4 * 287.05 * t_k)
        sigma = (t_k / 288.15) ** 4.2561
        cruise_cas_kt = min(
            descent_cas_kt,
            245.0 if flight.entry_alt_ft <= 10_500.0 else descent_cas_kt,
        )
        tas_mps = (cruise_cas_kt * M_PER_NM / 3600.0) / math.sqrt(max(sigma, 0.15))
        prof.cruise_mach = float(np.clip(tas_mps / a_mps, 0.30, 0.78))
        prof.climb_cas = min(prof.descent_cas, prof.speed_limit_ias)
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
                runway=flight.runway,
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
            runway=flight.runway,
        )

    def simulate_nodes_batch(
        self,
        specs: Sequence[tuple[ArrivalFlight, Sequence[WaypointNode], float, WindSpec, int, bool]],
    ) -> list[Trajectory4D]:
        """Simulate a batch of ``(flight, nodes, target_cas_kt, wind, n_tokens, off_chart)``."""
        jobs: list[tuple[object, object, object]] = []
        job_indices: list[int] = []
        job_keys: list[tuple] = []
        results: list[Trajectory4D | None] = [None] * len(specs)

        for idx, (flight, nodes, cas_kt, wind, n_tok, off_chart) in enumerate(specs):
            key = (flight, tuple(nodes), float(cas_kt), wind, int(n_tok), bool(off_chart))
            cached = self._nodes_cache.get(key)
            if cached is not None:
                results[idx] = cached
                self._nodes_cache.move_to_end(key)
                continue
            job = self._build_job(flight, nodes, cas_kt, wind)
            if job is None:
                res = Trajectory4D(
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
                    runway=flight.runway,
                )
                results[idx] = res
                self._nodes_cache[key] = res
            else:
                jobs.append(job)
                job_indices.append(idx)
                job_keys.append(key)

        if jobs:
            st_trajs = self._st.simulate_many(jobs)
            for job_i, key, st_tr in zip(job_indices, job_keys, st_trajs, strict=True):
                flight, _nodes, _cas, _wind, n_tok, off_chart = specs[job_i]
                res = self._to_trajectory4d(flight, st_tr, n_tok, off_chart=off_chart)
                results[job_i] = res
                self._nodes_cache[key] = res

        while len(self._nodes_cache) > 32_768:
            self._nodes_cache.popitem(last=False)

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
        rwy = self.env.runway_spec(flight.runway)
        for i, ch in enumerate(chains):
            key = (flight, ch, wind, off_chart)
            if key in self._chain_cache:
                out[i] = self._chain_cache[key]
                self._chain_cache.move_to_end(key)
                continue
            geom = build_edit_geometry(flight, ch, rwy.faf_gate, runway=rwy)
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
                    runway=flight.runway,
                )
            else:
                specs.append((flight, geom.nodes, geom.target_cas_kt, wind, ch.n_tokens, off_chart))
                valid_indices.append(i)
        if specs:
            sim_res = self.simulate_nodes_batch(specs)
            for idx, tr in zip(valid_indices, sim_res, strict=True):
                tr = replace(tr, n_structural=chains[idx].n_structural)
                out[idx] = tr
                self._chain_cache[flight, chains[idx], wind, off_chart] = tr
                if len(self._chain_cache) > 2048:
                    self._chain_cache.popitem(last=False)
        return [r for r in out if r is not None]

    def get_wave_nominals(self, wave: ArrivalWave) -> dict[str, NominalFlightInfo]:
        """Cached baseline nominal trajectories and reachable windows for every flight in ``wave``."""
        from mountaincarve.inner.candidates import generate_candidates

        for f in wave.flights:
            key = (wave.wind, f)
            if key in self._nominal_cache:
                continue
            rwy = self.env.runway_spec(f.runway)
            base = EditChain()
            length = build_edit_geometry(f, base, rwy.faf_gate, runway=rwy).total_length_nm
            # Vary only speed and the legal final station of the same tangent family.
            # This measures descent/deceleration time versus path length without
            # prescribing a lateral delay manoeuvre. Only flyable probes enter the fit.
            probes = [base]
            for cas in dict.fromkeys((f.entry_cas_kt, 195.0, 250.0, 290.0)):
                tokens = () if cas == f.entry_cas_kt else (Speed(0, cas),)
                for extension in (0.0, length / 6, length / 3, 2 * length / 3):
                    chain = EditChain(tokens=tokens, join=StabilizedJoin(
                        rwy.faf_gate.min_stabilized_nm + extension))
                    if chain != base:
                        probes.append(chain)
            trajs = self.simulate_chains_batch(f, probes, wave.wind)

            def flyable(tr):
                return (math.isfinite(tr.faf_time_s)
                        and check_trajectory_against_scheduled(tr, f.wake, [], self.env)[0])

            verified = [(ch, tr) for ch, tr in zip(probes, trajs, strict=True) if flyable(tr)]
            samples = []
            for ch, tr in verified:
                geom = build_edit_geometry(f, ch, rwy.faf_gate, runway=rwy)
                samples.append((geom.target_cas_kt, geom.total_length_nm,
                                tr.faf_time_s - f.entry_time_s))
            if not flyable(trajs[0]):
                candidates = generate_candidates(
                    f, 0.0, expanded=True, n_candidates=64, runway=rwy
                )
                rollouts = self.simulate_chains_batch(f, candidates, wave.wind)
                verified.extend((ch, tr) for ch, tr in zip(candidates, rollouts, strict=True)
                                if flyable(tr))
            if verified:
                fastest = min(verified, key=lambda pair: pair[1].faf_time_s)
                chain, reference = verified[0] if verified[0][0] == EditChain() else fastest
                t_nom = reference.faf_time_s
                t_min = fastest[1].faf_time_s
                # Scheduling horizon, not a claim that every time in the interval is reachable.
                t_max = t_nom + 450.0
            else:
                chain, reference = probes[0], trajs[0]  # retain the failure for diagnostics
                t_nom, t_min, t_max = math.inf, math.inf, -math.inf
            self._nominal_cache[key] = NominalFlightInfo(
                f.flight_id, reference, t_nom, t_min, t_max, chain, tuple(samples))
        return {f.flight_id: self._nominal_cache[(wave.wind, f)] for f in wave.flights}
