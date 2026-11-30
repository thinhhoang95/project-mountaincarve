"""Coarse 3D FAF-frame grid and arc-length occupancy (plan §2).

The FAF frame has the FAF at the origin, the extended final approach axis along
``-x``, and distances in NM. Cells are horizontal ``(x, y)`` squares stacked in
altitude bands (``z_edges`` in ft, typically 1,000-2,000 ft layers) so only
co-altitude flows attract each other.

Occupancy is the arc length (NM) a trajectory traverses inside each cell, not a
timestep count, so slow aircraft are not penalized for lingering.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from numpy.typing import ArrayLike, NDArray


@dataclass(frozen=True)
class Grid3D:
    """Regular horizontal grid with arbitrary altitude band edges.

    Arrays indexed by this grid have shape ``(nz, ny, nx)``.
    """

    x0: float  # NM, west edge
    y0: float  # NM, south edge
    cell_nm: float
    nx: int
    ny: int
    z_edges: tuple[float, ...]  # ft, strictly increasing, len = nz + 1

    @property
    def nz(self) -> int:
        return len(self.z_edges) - 1

    @property
    def shape(self) -> tuple[int, int, int]:
        return (self.nz, self.ny, self.nx)

    def zeros(self) -> NDArray[np.float64]:
        return np.zeros(self.shape)

    def cell_index(self, x: ArrayLike, y: ArrayLike, z: ArrayLike) -> NDArray[np.intp]:
        """Integer ``(k, j, i)`` cell indices, shape ``(n, 3)``; -1 rows for points outside."""
        x, y, z = (np.asarray(a, dtype=float) for a in (x, y, z))
        i = np.floor((x - self.x0) / self.cell_nm).astype(np.intp)
        j = np.floor((y - self.y0) / self.cell_nm).astype(np.intp)
        k = np.searchsorted(np.asarray(self.z_edges), z, side="right") - 1
        inside = (i >= 0) & (i < self.nx) & (j >= 0) & (j < self.ny) & (k >= 0) & (k < self.nz)
        idx = np.stack([k, j, i], axis=-1)
        idx[~inside] = -1
        return idx

    def occupancy(self, xyz: ArrayLike, max_step_frac: float = 0.25) -> NDArray[np.float64]:
        """Horizontal arc length (NM) of polyline ``xyz`` (shape ``(n, 3)``: NM, NM, ft) per cell.

        Each segment is split into pieces no longer than ``max_step_frac * cell_nm``
        and each piece's length is credited to the cell holding its midpoint. This
        is approximate at cell boundaries but conserves total in-grid length.
        """
        p = np.asarray(xyz, dtype=float)
        if p.ndim != 2 or p.shape[1] != 3:
            raise ValueError("xyz must have shape (n, 3)")
        out = self.zeros()
        if len(p) < 2:
            return out
        seg = np.diff(p, axis=0)
        seg_len = np.hypot(seg[:, 0], seg[:, 1])
        n_sub = np.maximum(1, np.ceil(seg_len / (max_step_frac * self.cell_nm))).astype(int)
        starts = np.repeat(p[:-1], n_sub, axis=0)
        deltas = np.repeat(seg / n_sub[:, None], n_sub, axis=0)
        offsets = np.arange(len(starts)) - np.repeat(np.cumsum(n_sub) - n_sub, n_sub) + 0.5
        mid = starts + deltas * offsets[:, None]
        piece_len = np.repeat(seg_len / n_sub, n_sub)
        idx = self.cell_index(mid[:, 0], mid[:, 1], mid[:, 2])
        ok = idx[:, 0] >= 0
        np.add.at(out, (idx[ok, 0], idx[ok, 1], idx[ok, 2]), piece_len[ok])
        return out
