"""Pure-geometry validation of extracted / polished procedure-chart branches.

Checks the prototype simulation assumptions of the TMA design plan (§4.2 step 1): minimum leg
length, RF radius vs ``R_min``, a stabilized straight final, bounded JOIN turn, keep-out
clearance and 1,000 ft vertical separation at lateral crossings between branches.

The module only reads attributes of ``ProcedureChart`` / ``ChartBranch`` (``branch_id``,
``nodes``, optional ``alt_profile_ft``), so it can be imported from the extractor and polisher
without an import cycle.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import numpy as np
from numpy.typing import NDArray

from mountaincarve.env import TmaEnvironment, env_runway_spec, env_same_runway
from mountaincarve.inner.simulator import min_turn_radius_nm

if TYPE_CHECKING:  # pragma: no cover
    from mountaincarve.chart.extract import ChartBranch, ProcedureChart

RF_CENTER_TOL_NM = 0.05
TANGENT_TOL_DEG = 4.0
_AXIS_TOL_NM = 1e-3
_MERGE_TOL_NM = 0.05


@dataclass(frozen=True)
class ChartViolation:
    branch_id: str
    kind: str
    detail: str


def _arc_sweep(node: Any, start: tuple[float, float]) -> tuple[float, float, float]:
    """Return (a0, signed sweep rad, radius from start) for an RF node about its centre."""
    cx, cy = float(node.center_x_nm), float(node.center_y_nm)
    a0 = math.atan2(start[1] - cy, start[0] - cx)
    a1 = math.atan2(node.y_nm - cy, node.x_nm - cx)
    if node.turn_left:
        sweep = (a1 - a0) % (2.0 * math.pi)
    else:
        sweep = -((a0 - a1) % (2.0 * math.pi))
    return a0, sweep, math.hypot(start[0] - cx, start[1] - cy)


def _rf_ok(node: Any) -> bool:
    return (
        node.kind == "RF"
        and node.center_x_nm is not None
        and node.center_y_nm is not None
        and node.radius_nm is not None
        and node.turn_left is not None
    )


def _sample(
    branch: Any, step_nm: float, densify: bool
) -> tuple[NDArray[np.float64], NDArray[np.float64]]:
    """Polyline (m, 2) and cumulative path length at each node (n,)."""
    nodes = branch.nodes
    pts: list[tuple[float, float]] = [(float(nodes[0].x_nm), float(nodes[0].y_nm))]
    node_idx = [0]
    for i in range(1, len(nodes)):
        p0 = pts[-1]
        nd = nodes[i]
        p1 = (float(nd.x_nm), float(nd.y_nm))
        if _rf_ok(nd):
            a0, sweep, r = _arc_sweep(nd, p0)
            n = max(1, int(math.ceil(abs(sweep) * r / step_nm)))
            cx, cy = float(nd.center_x_nm), float(nd.center_y_nm)
            for k in range(1, n):
                a = a0 + sweep * k / n
                pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
        elif densify:
            n = max(1, int(math.ceil(math.hypot(p1[0] - p0[0], p1[1] - p0[1]) / step_nm)))
            for k in range(1, n):
                f = k / n
                pts.append((p0[0] + f * (p1[0] - p0[0]), p0[1] + f * (p1[1] - p0[1])))
        pts.append(p1)
        node_idx.append(len(pts) - 1)
    arr = np.asarray(pts, dtype=float)
    cum = np.concatenate([[0.0], np.cumsum(np.hypot(*np.diff(arr, axis=0).T))])
    return arr, cum[node_idx]


def branch_polyline(branch: ChartBranch, *, arc_step_nm: float = 0.25) -> NDArray[np.float64]:
    """(m, 2) NM polyline through the branch nodes with RF arcs sampled every ``arc_step_nm``."""
    return _sample(branch, arc_step_nm, densify=False)[0]


def _tangent(node: Any, angle: float) -> tuple[float, float]:
    if node.turn_left:
        return -math.sin(angle), math.cos(angle)
    return math.sin(angle), -math.cos(angle)


def _angle_between(u: tuple[float, float], v: tuple[float, float]) -> float:
    cross = u[0] * v[1] - u[1] * v[0]
    dot = u[0] * v[0] + u[1] * v[1]
    return abs(math.degrees(math.atan2(cross, dot)))


def _unit(p0: tuple[float, float], p1: tuple[float, float]) -> tuple[float, float] | None:
    d = math.hypot(p1[0] - p0[0], p1[1] - p0[1])
    if d < 1e-9:
        return None
    return (p1[0] - p0[0]) / d, (p1[1] - p0[1]) / d


def _alt_profile(branch: Any) -> NDArray[np.float64] | None:
    prof = getattr(branch, "alt_profile_ft", None)
    if prof is None or len(prof) != len(branch.nodes):
        return None
    return np.asarray(prof, dtype=float)


def validate_branch(
    branch: ChartBranch,
    env: TmaEnvironment,
    *,
    max_cas_kt: float = 280.0,
    min_leg_nm: float = 2.5,
    min_final_nm: float | None = None,
    max_join_turn_deg: float = 30.0,
    rf_alt_ft: float = 8_000.0,
    arc_step_nm: float = 0.25,
) -> list[ChartViolation]:
    """Check one branch against the prototype geometry limits (see module docstring)."""
    bid = str(branch.branch_id)
    out: list[ChartViolation] = []

    def add(kind: str, detail: str) -> None:
        out.append(ChartViolation(bid, kind, detail))

    nodes = tuple(branch.nodes)
    n = len(nodes)
    if n < 3:
        add("structure", f"needs at least IF, JOIN, FAF nodes, got {n}")
        return out
    rwy = env_runway_spec(env, getattr(branch, "runway", ""))
    if min_final_nm is None:
        min_final_nm = float(rwy.faf_gate.min_stabilized_nm)
    pos = [(float(nd.x_nm), float(nd.y_nm)) for nd in nodes]
    lpos = [rwy.to_local(x, y) for x, y in pos]

    if nodes[0].kind != "IF":
        add("structure", f"first node kind is {nodes[0].kind!r}, expected 'IF'")
    if math.hypot(*lpos[-1]) > _AXIS_TOL_NM:
        add("structure", f"last node {pos[-1]} is not the FAF origin")
    jx, jy = lpos[-2]
    if abs(jy) > _AXIS_TOL_NM or jx >= 0.0:
        add("structure", f"JOIN ({jx:.3f}, {jy:.3f}) is not on the negative x-axis")

    r_min = min_turn_radius_nm(max_cas_kt, rf_alt_ft)
    for i in range(1, n):
        nd = nodes[i]
        if nd.kind == "RF":
            if not _rf_ok(nd):
                add("rf_geometry", f"RF node {i} lacks centre/radius/turn direction")
                continue
            a0, sweep, r_start = _arc_sweep(nd, pos[i - 1])
            r_end = math.hypot(pos[i][0] - nd.center_x_nm, pos[i][1] - nd.center_y_nm)
            rad = float(nd.radius_nm)
            if rad < r_min - 1e-9:
                add("rf_radius", f"RF {i} radius {rad:.2f} NM < R_min {r_min:.2f} NM "
                    f"({max_cas_kt:.0f} kt at {rf_alt_ft:.0f} ft)")
            if abs(r_start - rad) > RF_CENTER_TOL_NM or abs(r_end - rad) > RF_CENTER_TOL_NM:
                add("rf_geometry", f"RF {i} endpoints at {r_start:.2f}/{r_end:.2f} NM from "
                    f"centre, radius is {rad:.2f} NM")
            arc_len = abs(sweep) * rad
            if arc_len < min_leg_nm:
                add("min_leg", f"RF {i} arc length {arc_len:.2f} NM < {min_leg_nm:.2f} NM")
            # direction: sweep sign is derived from turn_left, so check it is not the long way
            if abs(sweep) > math.pi * 1.5:
                add("rf_geometry", f"RF {i} sweeps {math.degrees(abs(sweep)):.0f} deg; "
                    f"turn direction inconsistent with endpoints")
            a1 = a0 + sweep
            t_start = _tangent(nd, a0)
            t_end = _tangent(nd, a1)
            if i >= 2 and nodes[i - 1].kind != "RF":
                d_in = _unit(pos[i - 2], pos[i - 1])
                if d_in is not None and _angle_between(d_in, t_start) > TANGENT_TOL_DEG:
                    add("rf_geometry", f"RF {i} not tangent to inbound leg "
                        f"({_angle_between(d_in, t_start):.1f} deg off)")
            if i + 1 < n and nodes[i + 1].kind != "RF":
                d_out = _unit(pos[i], pos[i + 1])
                if d_out is not None and _angle_between(d_out, t_end) > TANGENT_TOL_DEG:
                    add("rf_geometry", f"RF {i} not tangent to outbound leg "
                        f"({_angle_between(d_out, t_end):.1f} deg off)")
        elif i < n - 1:
            leg = math.hypot(pos[i][0] - pos[i - 1][0], pos[i][1] - pos[i - 1][1])
            if leg < min_leg_nm:
                add("min_leg", f"TF leg {i - 1}->{i} length {leg:.2f} NM < {min_leg_nm:.2f} NM")

    if nodes[-1].kind == "RF":
        add("final_alignment", "final node is an RF arc; the final leg must be a straight TF")
    final_len = lpos[-1][0] - lpos[-2][0]
    if final_len < min_final_nm - 1e-9:
        add("final_length", f"final leg {final_len:.2f} NM < {min_final_nm:.2f} NM")
    d_fin = _unit(lpos[-2], lpos[-1])
    if d_fin is not None and _angle_between(d_fin, (1.0, 0.0)) > 1.0:
        add("final_alignment", "final leg does not run along +x")
    # track at JOIN: tangent of an arriving RF, else the incoming straight leg
    if nodes[-2].kind == "RF" and _rf_ok(nodes[-2]):
        a0, sweep, _ = _arc_sweep(nodes[-2], pos[-3])
        d_join: tuple[float, float] | None = _tangent(nodes[-2], a0 + sweep)
    else:
        d_join = _unit(pos[-3], pos[-2])
    if d_join is not None:
        rwy_dir = (math.cos(rwy.course_rad), math.sin(rwy.course_rad))
        turn = _angle_between(d_join, rwy_dir)
        if turn > max_join_turn_deg:
            add("join_angle", f"track change at JOIN {turn:.1f} deg > {max_join_turn_deg:.1f} deg")

    if env.keep_outs:
        pts, node_s = _sample(branch, arc_step_nm, densify=True)
        prof = _alt_profile(branch)
        if len(pts) >= 2:
            cum = np.concatenate([[0.0], np.cumsum(np.hypot(*np.diff(pts, axis=0).T))])
        else:
            cum = np.zeros(len(pts))
        for zone in env.keep_outs:
            if prof is not None:
                z = np.interp(cum, node_s, prof)
                note = ""
            else:
                z = np.full(len(pts), 0.5 * (zone.z_min_ft + zone.z_max_ft))
                note = " (altitude unknown: tested inside the zone's altitude band)"
            if zone.violated_by(np.column_stack([pts, z])):
                add("keep_out", f"path enters keep-out zone {zone.name!r}{note}")
    return out


def _crossings(
    a: NDArray[np.float64], b: NDArray[np.float64]
) -> list[tuple[float, float, float, float]]:
    """Proper segment intersections: (x, y, arclen index-pos in a, in b) as (x, y, ia, ib)."""
    p = a[:-1][:, None, :]
    r = (a[1:] - a[:-1])[:, None, :]
    q = b[:-1][None, :, :]
    s = (b[1:] - b[:-1])[None, :, :]
    denom = r[..., 0] * s[..., 1] - r[..., 1] * s[..., 0]
    qp = q - p
    with np.errstate(divide="ignore", invalid="ignore"):
        t = (qp[..., 0] * s[..., 1] - qp[..., 1] * s[..., 0]) / denom
        u = (qp[..., 0] * r[..., 1] - qp[..., 1] * r[..., 0]) / denom
    eps = 1e-9
    ok = (np.abs(denom) > 1e-12) & (t > eps) & (t < 1 - eps) & (u > eps) & (u < 1 - eps)
    res = []
    for i, j in zip(*np.nonzero(ok), strict=True):
        pt = p[i, 0] + t[i, j] * r[i, 0]
        res.append((float(pt[0]), float(pt[1]), float(i + t[i, j]), float(j + u[i, j])))
    return res


def _at(pts: NDArray[np.float64], cum: NDArray[np.float64], pos: float) -> float:
    k = int(min(math.floor(pos), len(pts) - 2))
    return float(cum[k] + (pos - k) * (cum[k + 1] - cum[k]))


def validate_chart(chart: ProcedureChart, env: TmaEnvironment, **kw: Any) -> list[ChartViolation]:
    """Validate every branch plus pairwise vertical separation at lateral crossings."""
    branches = list(chart.branches)
    out: list[ChartViolation] = []
    for br in branches:
        out.extend(validate_branch(br, env, **kw))

    min_final = kw.get("min_final_nm")
    if min_final is None:
        min_final = float(env.faf_gate.min_stabilized_nm)
    arc_step = float(kw.get("arc_step_nm", 0.25))
    x_cut = -(min_final + 0.5)
    sampled = []
    for br in branches:
        if len(br.nodes) < 2:
            sampled.append(None)
            continue
        pts, node_s = _sample(br, arc_step, densify=False)
        cum = np.concatenate([[0.0], np.cumsum(np.hypot(*np.diff(pts, axis=0).T))])
        sampled.append((pts, cum, node_s, _alt_profile(br)))

    for i in range(len(branches)):
        for j in range(i + 1, len(branches)):
            if sampled[i] is None or sampled[j] is None:
                continue
            pa, ca, sa, alt_a = sampled[i]
            pb, cb, sb, alt_b = sampled[j]
            fixes_a = np.array([(nd.x_nm, nd.y_nm) for nd in branches[i].nodes], dtype=float)
            fixes_b = np.array([(nd.x_nm, nd.y_nm) for nd in branches[j].nodes], dtype=float)
            rwy_i = getattr(branches[i], "runway", "")
            rwy_j = getattr(branches[j], "runway", "")
            same_rwy = env_same_runway(env, rwy_i, rwy_j)
            rwy_spec = env_runway_spec(env, rwy_i) if same_rwy else None
            seen: list[tuple[float, float]] = []
            for x, y, ia, ib in _crossings(pa, pb):
                if same_rwy and rwy_spec is not None:
                    lx, ly = rwy_spec.to_local(x, y)
                    rwy_x_cut = -(
                        float(kw.get("min_final_nm") or rwy_spec.faf_gate.min_stabilized_nm) + 0.5
                    )
                    if lx >= rwy_x_cut and abs(ly) <= 1.0:
                        continue
                # Chords that approximate the same banked merge at different
                # sampling phases cross repeatedly inside the true circle.
                # Such intersections are absent on the actual codirectional RF.
                along_a, along_b = _at(pa,ca,ia), _at(pb,cb,ib)
                leg_a = branches[i].nodes[np.searchsorted(sa, along_a)]
                leg_b = branches[j].nodes[np.searchsorted(sb, along_b)]
                if (_rf_ok(leg_a) and _rf_ok(leg_b) and leg_a.turn_left == leg_b.turn_left
                    and abs(leg_a.center_x_nm - leg_b.center_x_nm) < 1e-9
                    and abs(leg_a.center_y_nm - leg_b.center_y_nm) < 1e-9
                    and abs(leg_a.radius_nm - leg_b.radius_nm) < 1e-9):
                    continue
                xy = np.array([x, y])
                near_a = np.min(np.hypot(*(fixes_a - xy).T)) < _MERGE_TOL_NM
                near_b = np.min(np.hypot(*(fixes_b - xy).T)) < _MERGE_TOL_NM
                if near_a and near_b:
                    continue  # shared fix: a merge, not a crossing
                if any(math.hypot(x - sx, y - sy) < _MERGE_TOL_NM for sx, sy in seen):
                    continue
                seen.append((x, y))
                where = f"({x:.1f}, {y:.1f}) NM"
                names = f"{branches[i].branch_id} x {branches[j].branch_id}"
                if alt_a is None or alt_b is None:
                    out.append(ChartViolation(
                        str(branches[i].branch_id), "crossing_altitude",
                        f"{names} cross at {where} but an altitude profile is missing"))
                    continue
                za = float(np.interp(_at(pa, ca, ia), sa, alt_a))
                zb = float(np.interp(_at(pb, cb, ib), sb, alt_b))
                if abs(za - zb) < env.vertical_sep_ft:
                    out.append(ChartViolation(
                        str(branches[i].branch_id), "crossing_altitude",
                        f"{names} cross at {where} with {abs(za - zb):.0f} ft separation "
                        f"< {env.vertical_sep_ft:.0f} ft ({branches[j].branch_id} "
                        f"at {zb:.0f} ft, {branches[i].branch_id} at {za:.0f} ft)"))
    return out
