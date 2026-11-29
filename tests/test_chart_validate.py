"""Unit tests for the pure-geometry chart validator (hand-built branches, no Strangetide)."""

from __future__ import annotations

from types import SimpleNamespace

import numpy as np

from mountaincarve.chart.validate import (
    ChartViolation,
    branch_polyline,
    validate_branch,
    validate_chart,
)
from mountaincarve.env import KeepOutZone, TmaEnvironment
from mountaincarve.grid import Grid3D
from mountaincarve.inner.simulator import WaypointNode


def _env(keep_outs: tuple[KeepOutZone, ...] = ()) -> TmaEnvironment:
    grid = Grid3D(-40.0, -40.0, 2.0, 40, 40, (0.0, 5000.0, 10000.0, 20000.0))
    return TmaEnvironment(name="t", frame=None, grid=grid, keep_outs=keep_outs)  # type: ignore[arg-type]


def _branch(nodes, alt=None, bid="B"):
    return SimpleNamespace(branch_id=bid, entry_fix="E", nodes=tuple(nodes), alt_profile_ft=alt)


def _fillet_branch(r: float = 5.0, x_if: float = -12.0, tf_dx: float = 0.0, alt=None):
    """IF -> TF (north) -> RF right turn onto the +x final -> FAF. RF end is JOIN at (x+r, 0)."""
    return _branch(
        [
            WaypointNode(x_if, -r - 20.0, "IF"),
            WaypointNode(x_if + tf_dx, -r, "TF"),
            WaypointNode(x_if + r, 0.0, "RF", x_if + r, -r, r, False),
            WaypointNode(0.0, 0.0, "TF"),
        ],
        alt,
    )


def _kinds(viol: list[ChartViolation]) -> set[str]:
    return {v.kind for v in viol}


def test_clean_branch_has_no_violations() -> None:
    assert validate_branch(_fillet_branch(), _env()) == []


def test_polyline_samples_arc() -> None:
    pl = branch_polyline(_fillet_branch(), arc_step_nm=0.25)
    assert pl.shape[1] == 2 and len(pl) > 4 + 25  # quarter arc of R=5 is 7.85 NM
    c = np.array([-7.0, -5.0])
    arc = pl[(pl[:, 1] > -5.0) & (pl[:, 1] < 0.0)]
    assert np.allclose(np.hypot(*(arc - c).T), 5.0, atol=1e-6)


def test_structure_violations() -> None:
    assert _kinds(validate_branch(_branch([WaypointNode(-10, 0, "IF")]), _env())) == {"structure"}
    b = _branch(
        [WaypointNode(-20, 5, "TF"), WaypointNode(-8, 1.0, "TF"), WaypointNode(1.0, 0.0, "TF")]
    )
    v = validate_branch(b, _env())
    assert "structure" in _kinds(v)
    assert sum(x.kind == "structure" for x in v) == 3


def test_min_leg() -> None:
    b = _branch(
        [WaypointNode(-30, 0, "IF"), WaypointNode(-28.5, 0, "TF"), WaypointNode(-8, 0, "TF"),
         WaypointNode(0, 0, "TF")]
    )
    assert _kinds(validate_branch(b, _env())) == {"min_leg"}


def test_rf_radius_too_tight() -> None:
    v = validate_branch(_fillet_branch(r=2.0), _env())
    assert "rf_radius" in _kinds(v)
    assert "rf_geometry" not in _kinds(v)


def test_rf_geometry_broken_when_preceding_tf_moved() -> None:
    v = validate_branch(_fillet_branch(tf_dx=-2.0), _env())
    assert "rf_geometry" in _kinds(v)


def test_rf_wrong_turn_direction() -> None:
    b = _fillet_branch()
    nodes = list(b.nodes)
    rf = nodes[2]
    nodes[2] = WaypointNode(rf.x_nm, rf.y_nm, "RF", rf.center_x_nm, rf.center_y_nm, 5.0, True)
    assert "rf_geometry" in _kinds(validate_branch(_branch(nodes), _env()))


def test_final_length_and_alignment() -> None:
    assert "final_length" in _kinds(validate_branch(_fillet_branch(x_if=-8.0), _env()))
    b = _branch(
        [WaypointNode(-30, 0, "IF"), WaypointNode(-20, 0, "TF"),
         WaypointNode(-8, 0, "RF", -8, 5, 5.0, True), WaypointNode(0, 0, "RF", 0, 5, 5.0, True)]
    )
    assert "final_alignment" in _kinds(validate_branch(b, _env()))


def test_join_angle() -> None:
    b = _branch(
        [WaypointNode(-20, -10, "IF"), WaypointNode(-8, 0, "TF"), WaypointNode(0, 0, "TF")]
    )
    assert _kinds(validate_branch(b, _env())) == {"join_angle"}
    assert validate_branch(b, _env(), max_join_turn_deg=45.0) == []


def test_keep_out_between_nodes_with_and_without_altitude() -> None:
    zone = KeepOutZone("dep", ((-13.0, -17.0), (-11.0, -17.0), (-11.0, -13.0), (-13.0, -13.0)),
                       z_min_ft=0.0, z_max_ft=6000.0)
    env = _env((zone,))
    # leg IF(-12,-25) -> TF(-12,-5) passes through the box; no node inside it
    low = _fillet_branch(alt=(4000.0, 4000.0, 3000.0, 3000.0))
    v = validate_branch(low, env)
    assert _kinds(v) == {"keep_out"} and "unknown" not in v[0].detail
    high = _fillet_branch(alt=(9000.0, 9000.0, 3000.0, 3000.0))
    assert validate_branch(high, env) == []  # still above 6000 ft at the box
    v2 = validate_branch(_fillet_branch(), env)
    assert _kinds(v2) == {"keep_out"} and "altitude unknown" in v2[0].detail


def _straight(bid: str, y0: float, join_x: float, alt: float | None):
    nodes = [
        WaypointNode(-30, y0, "IF"),
        WaypointNode(join_x, 0.0, "TF"),
        WaypointNode(0.0, 0.0, "TF"),
    ]
    return _branch(nodes, None if alt is None else (alt, alt, alt), bid)


def _crossing_chart(alt_b: float | None, alt_a: float | None = 8000.0):
    a = _straight("A", -10.0, -8.0, alt_a)
    b = _branch(
        [WaypointNode(-30, 12, "IF"), WaypointNode(-15, -8, "TF"), WaypointNode(-6, 0, "TF"),
         WaypointNode(0, 0, "TF")],
        None if alt_b is None else (alt_b,) * 4,
        "B",
    )
    return SimpleNamespace(branches=(a, b))


def _cross_kinds(chart) -> list[ChartViolation]:
    return [v for v in validate_chart(chart, _env()) if v.kind == "crossing_altitude"]


def test_crossing_500_ft_flagged_2000_ft_ok() -> None:
    bad = _cross_kinds(_crossing_chart(8500.0))
    assert len(bad) == 1 and bad[0].branch_id == "A" and "B" in bad[0].detail
    assert _cross_kinds(_crossing_chart(10000.0)) == []


def test_crossing_missing_profile_flagged() -> None:
    v = _cross_kinds(_crossing_chart(None))
    assert len(v) == 1 and "missing" in v[0].detail


def test_merge_at_shared_fix_is_not_a_crossing() -> None:
    a = _straight("A", -10.0, -8.0, 8000.0)
    b = _straight("B", 10.0, -8.0, 8000.0)  # same JOIN and final, same altitude
    assert _cross_kinds(SimpleNamespace(branches=(a, b))) == []
    # upstream shared fix (mid-route merge) at the same altitude
    c = _branch([WaypointNode(-30, 6, "IF"), WaypointNode(-15, 0, "TF"),
                 WaypointNode(-8, 0, "TF"), WaypointNode(0, 0, "TF")], (8000.0,) * 4, "C")
    d = _branch([WaypointNode(-30, -6, "IF"), WaypointNode(-15, 0, "TF"),
                 WaypointNode(-8, 0, "TF"), WaypointNode(0, 0, "TF")], (8000.0,) * 4, "D")
    assert _cross_kinds(SimpleNamespace(branches=(c, d))) == []
