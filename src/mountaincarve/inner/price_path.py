"""Price-grid best responses reduced to one or two flyable structural offsets."""

from __future__ import annotations

import math
from functools import lru_cache

import numpy as np
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import dijkstra

from mountaincarve.env import ArrivalFlight, TmaEnvironment, env_runway_spec
from mountaincarve.grid import Grid3D
from mountaincarve.inner.grammar import MAX_OFFSET_NM, Dogleg, EditChain
from mountaincarve.inner.prescreen import nominal_profile
from mountaincarve.inner.simulator import NominalFlightInfo, approach_axis, build_edit_geometry


@lru_cache(maxsize=8)
def _edges(grid: Grid3D):
    """Eight-neighbour horizontal graph in row-major grid order."""
    ids = np.arange(grid.nx * grid.ny).reshape(grid.ny, grid.nx)
    row, col, lengths = [], [], []
    for dj, di in ((0, 1), (1, 0), (1, 1), (1, -1)):
        a = ids[:grid.ny-dj, max(0, -di):min(grid.nx, grid.nx-di)].ravel()
        b = ids[dj:, max(0, di):min(grid.nx, grid.nx+di)].ravel()
        row.extend((a, b))
        col.extend((b, a))
        lengths.extend((np.full(a.size, grid.cell_nm * math.hypot(di, dj)),) * 2)
    j, i = np.indices(ids.shape)
    return (np.concatenate(row), np.concatenate(col), np.concatenate(lengths),
            (grid.x0 + (i.ravel()+0.5)*grid.cell_nm),
            (grid.y0 + (j.ravel()+0.5)*grid.cell_nm))


def _bends(path, axis):
    """Split at maximum signed offset, then at maximum residual from the two-leg path."""
    sd = np.array([axis.coordinates(x, y) for x, y in path])
    s, d = sd.T
    valid = (s > 0) & (s < 1) & (abs(d) <= MAX_OFFSET_NM)
    if not valid.any():
        return []
    first = int(np.argmax(np.where(valid, abs(d), -1)))
    if abs(d[first]) < 1e-7:
        return []
    one = Dogleg(float(s[first]), float(d[first]))
    out = [EditChain(structural=(one,))]
    residual = abs(d - np.interp(s, [0, one.s, 1], [0, one.d_nm, 0]))
    valid &= abs(s-one.s) > 1e-6
    if valid.any():
        k = int(np.argmax(np.where(valid, residual, -1)))
        two = Dogleg(float(s[k]), float(d[k]))
        out.append(EditChain(structural=tuple(sorted((one, two), key=lambda pt: pt.s))))
    return out


def price_paths(flight: ArrivalFlight, info: NominalFlightInfo, env: TmaEnvironment,
                weights: np.ndarray) -> dict[int, tuple[EditChain, ...]]:
    """Use altitude-conditioned tolls and keep-outs on paths to the base tangent point."""
    rwy = env_runway_spec(env, flight.runway)
    axis = approach_axis(flight, rwy.faf_gate.min_stabilized_nm, runway=rwy)
    if axis.length < env.grid.cell_nm:
        return {}
    grid = env.grid
    row, col, length, x, y = _edges(grid)
    tx = axis.x + axis.length * math.cos(axis.heading)
    ty = axis.y + axis.length * math.sin(axis.heading)
    geom = build_edit_geometry(flight, EditChain(), rwy.faf_gate, runway=rwy)
    to_go = np.hypot(x-tx, y-ty) + geom.total_length_nm - axis.length
    profile = nominal_profile(info)
    if profile is None:
        return {}
    z = np.interp(to_go, profile.d_nm, profile.z_ft)
    k = np.searchsorted(grid.z_edges, z, side="right") - 1
    blocked = (k < 0) | (k >= grid.nz)
    for zone in env.keep_outs:
        blocked |= zone.contains_points(x, y, z)
    cell = np.arange(x.size)
    price = weights[k.clip(0, grid.nz-1), cell // grid.nx, cell % grid.nx]
    usable = ~(blocked[row] | blocked[col])
    roots = grid.cell_index([axis.x, tx], [axis.y, ty],
                            np.interp([geom.total_length_nm, geom.total_length_nm-axis.length],
                                      profile.d_nm, profile.z_ft))
    if np.any(roots < 0):
        return {}
    start, end = roots[:, 1]*grid.nx + roots[:, 2]
    rr, cc = row[usable], col[usable]
    toll = (price[rr]+price[cc])/2
    dist_cost = (env.cost_weights.w_fuel * info.nominal_traj.fuel_kg/max(geom.total_length_nm, 1)
                 + env.cost_weights.w_delay/profile.gs_far_nm_s)
    # For delayed flights, a cheapest unconstrained path can arrive too early.
    # Compare paths through points on successive extra-distance ellipses. Two
    # shortest-path trees supply all via costs under the same altitude/toll field.
    dx, dy = x-axis.x, y-axis.y
    c, sn = math.cos(axis.heading), math.sin(axis.heading)
    station = (dx*c + dy*sn) / axis.length
    offset = -dx*sn + dy*c
    extra = np.hypot(dx, dy) + np.hypot(x-tx, y-ty) - axis.length
    bins = np.rint(extra / grid.cell_nm).astype(int)
    inside = (station > 0.05) & (station < 0.95) & (abs(offset) <= MAX_OFFSET_NM)
    bins_available = np.unique(bins[inside & (bins > 0)])
    options = {}

    def walk(prev, node, root):
        path = [node]
        while path[-1] != root:
            path.append(int(prev[path[-1]]))
        return path

    for scale in (1, 0.25, 0.0625):
        costs = length[usable] * (max(1e-8, scale * dist_cost) + toll)
        graph = csr_matrix((costs, (rr, cc)), shape=(x.size, x.size))
        distance, prev = dijkstra(graph, indices=[start, end], return_predecessors=True)
        if not np.isfinite(distance[0, end]):
            continue
        vias = [(0, end)]
        via_cost = distance[0] + distance[1]
        for bucket in bins_available:
            for side in (-1, 1):
                mask = inside & (bins == bucket) & (side * offset > 0) & np.isfinite(via_cost)
                if np.any(mask):
                    vias.append((bucket, int(np.argmin(np.where(mask, via_cost, np.inf)))))
        for bucket, via in vias:
            indices = walk(prev[0], via, start)[::-1] + walk(prev[1], via, end)[1:]
            path = np.column_stack([x[indices], y[indices]])
            family = options.setdefault(int(bucket), {})
            for ch in _bends(path, axis):
                family[ch] = None
    return {k: tuple(v) for k, v in options.items() if v}
