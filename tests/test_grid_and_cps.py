from __future__ import annotations

import itertools

import numpy as np
import pytest

from mountaincarve.grid import Grid3D
from mountaincarve.inner.cps import cps_candidates, separation_time, target_slot
from mountaincarve.inner.grammar import EditChain, Speed, StabilizedJoin, Vector

GRID = Grid3D(x0=-40.0, y0=-20.0, cell_nm=2.0, nx=40, ny=20, z_edges=(0, 2000, 4000, 6000))


def test_occupancy_conserves_arc_length() -> None:
    path = np.array([[-35.0, 10.0, 5000.0], [-10.0, 0.0, 3000.0], [0.0, 0.0, 1500.0]])
    occ = GRID.occupancy(path)
    expected = np.hypot(25.0, 10.0) + 10.0
    assert occ.sum() == pytest.approx(expected)
    assert occ[2].sum() > 0 and occ[0].sum() > 0  # descends through bands


def test_occupancy_ignores_outside_grid() -> None:
    occ = GRID.occupancy(np.array([[-60.0, 0.0, 1000.0], [-50.0, 0.0, 1000.0]]))
    assert occ.sum() == 0


def _sequences(n: int, cps: int) -> set[tuple[int, ...]]:
    out: set[tuple[int, ...]] = set()

    def dfs(seq: tuple[int, ...], unsched: dict[int, int]) -> None:
        if not unsched:
            out.add(seq)
            return
        cands = cps_candidates(len(seq) + 1, unsched, cps)
        for a in cands or []:
            dfs(seq + (a,), {k: v for k, v in unsched.items() if k != a})

    dfs((), {i: i for i in range(1, n + 1)})
    return out


@pytest.mark.parametrize(("n", "cps"), [(4, 1), (4, 2), (6, 2)])
def test_cps_matches_position_bounds(n: int, cps: int) -> None:
    valid = {
        p
        for p in itertools.permutations(range(1, n + 1))
        if all(abs(m - r0) <= cps for m, r0 in enumerate(p, start=1))
    }
    assert _sequences(n, cps) == valid


def test_cps_plan_example() -> None:
    assert (2, 3, 4, 1) not in _sequences(4, 2)  # A postponed by 3


def test_target_slot() -> None:
    t_sep = separation_time([(100.0, 90.0), (150.0, 60.0)])
    assert t_sep == 210.0
    assert target_slot(t_sep, 180.0, 300.0) == 210.0
    assert target_slot(separation_time([]), 180.0, 300.0) == 180.0
    assert target_slot(t_sep, 100.0, 200.0) is None


def test_edit_chain_limits() -> None:
    EditChain((Speed(0, 220), Vector(30, 30, 5)))
    with pytest.raises(ValueError):
        EditChain((Speed(0, 220), Speed(10, 210), Speed(20, 200)))
    with pytest.raises(ValueError):
        StabilizedJoin(s_join_nm=3.0)
