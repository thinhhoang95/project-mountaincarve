"""Route-graph extraction: overlap band, gates, sharing, delay elements, audit metrics."""

from __future__ import annotations

import dataclasses
import math
from types import SimpleNamespace

import numpy as np
import pytest

from mountaincarve.adsb.waves import make_kdfw_env
from mountaincarve.chart import graph as G
from mountaincarve.chart.extract import ChartBranch, ProcedureChart, StretchVariant
from mountaincarve.chart.sequencer import ChartSequencerConfig, chart_levers_for_flight
from mountaincarve.env import ArrivalFlight, ArrivalWave
from mountaincarve.inner.simulator import WaypointNode, min_turn_radius_nm

ENV = make_kdfw_env(("36L", "35C", "35R"), cell_nm=2.0)
CFG = G.RouteGraphConfig()
RADIUS = CFG.radius_factor * min_turn_radius_nm(CFG.max_cas_kt, CFG.rf_alt_ft)
RWYS = {r.ident: r for r in ENV.runways}
S_JOIN = {r: 4.0 for r in RWYS}
NE, SE = (26.7, -27.0), (-24.1, -29.4)


def _line(p, q, kind0="IF"):
    return [WaypointNode(p[0], p[1], kind0), WaypointNode(q[0], q[1])]


def _sampled(p, q):
    return G.sample_route(_line(p, q), 0.5)


def _branch(bid, pts, runway="36L", entry="NW", stretch=(), support=1):
    nodes = tuple(
        WaypointNode(x, y, "IF" if i == 0 else "TF", ident=f"{bid}{i}") for i, (x, y) in enumerate(pts)
    )
    return ChartBranch(bid, entry, nodes, support_count=support, runway=runway, stretch=tuple(stretch))


# --- hysteresis band ----------------------------------------------------------------------------


def test_matched_runs_needs_a_sustained_close_run():
    assert G.matched_runs(_sampled((0, 0), (20, 0)), _sampled((0, 1.5), (20, 1.5)), CFG)
    # 2.4 NM apart never enters the 2 NM start band, although it is inside the 3 NM keep band
    assert not G.matched_runs(_sampled((0, 0), (20, 0)), _sampled((0, 2.4), (20, 2.4)), CFG)
    # a crossing is close only briefly
    assert not G.matched_runs(_sampled((0, -10), (20, 10)), _sampled((0, 10), (20, -10)), CFG)
    # opposite direction is never the same segment
    assert not G.matched_runs(_sampled((0, 0), (20, 0)), _sampled((20, 1.0), (0, 1.0)), CFG)


def test_matched_runs_keep_band_extends_the_run_past_the_start_band():
    a = _sampled((0, 0), (30, 0))
    b = _sampled((0, 1.0), (30, 3.4))  # 2 NM apart at x = 12.5, 3 NM apart at x = 25
    (a0, a1, _, _), = G.matched_runs(a, b, CFG)
    assert a0 == pytest.approx(0.0, abs=0.6)
    assert 23.0 <= a1 <= 26.0


# --- entry gates --------------------------------------------------------------------------------


def test_entry_gates_cover_and_do_not_depend_on_order():
    rng = np.random.default_rng(3)
    main = rng.normal((27.0, -27.0), 1.5, size=(30, 2))
    side = rng.normal((35.0, -12.0), 1.0, size=(4, 2))
    pts = np.vstack([main, side])
    gates = G.entry_gates(pts, 8.0)
    assert len(gates) == 2
    assert sorted(len(m) for _, m in gates) == [4, 30]
    perm = rng.permutation(len(pts))
    again = G.entry_gates(pts[perm], 8.0)
    assert np.allclose(sorted(c for c, _ in again), sorted(c for c, _ in gates))


# --- prefix sharing -----------------------------------------------------------------------------


def _fan(start):
    fixes = G._prefix_tree(start, dict.fromkeys(RWYS, 1.0), RWYS, S_JOIN, RADIUS, CFG)
    return {r: G._assemble(start, fixes[r], RWYS[r], S_JOIN[r], RADIUS) for r in RWYS}


@pytest.mark.parametrize("start", [NE, SE])
def test_routes_from_one_gate_share_a_trunk_then_diverge(start):
    routes = _fan(start)
    second = {(round(n[1].x_nm, 6), round(n[1].y_nm, 6)) for n in routes.values()}
    assert len(second) == 1, "all runways leave the gate on one trunk leg to one diverge fix"
    trunk = G._dist(start, next(iter(second)))
    assert trunk >= CFG.min_first_leg_nm
    for nodes in routes.values():
        a, b, c = nodes[0], nodes[1], nodes[2]
        turn = G._angle_deg(
            math.atan2(b.y_nm - a.y_nm, b.x_nm - a.x_nm), math.atan2(c.y_nm - b.y_nm, c.x_nm - b.x_nm)
        )
        assert turn <= CFG.max_diverge_turn_deg + 1e-6
    chart = ProcedureChart(
        "fan",
        tuple(ChartBranch(f"X_{r}", "X", tuple(n), runway=r) for r, n in routes.items()),
    )
    assert G.duplicate_runs(chart, CFG) == []
    # sharing the trunk is worth most of the fan's length
    m = G.structure_metrics(chart)
    assert m["edge_nm"] < m["itinerary_nm"] - 1.5 * trunk


# --- audit --------------------------------------------------------------------------------------


def test_duplicate_runs_flags_close_parallels_but_not_shared_legs():
    a = _branch("A", [(40, 20), (10, 5), (-8, 0), (0, 0)])
    near = _branch("B", [(40, 21), (10, 6), (-8, 0), (0, 0)])
    assert G.duplicate_runs(ProcedureChart("dup", (a, near)), CFG)
    same = dataclasses.replace(a, branch_id="C")
    assert G.duplicate_runs(ProcedureChart("shared", (a, same)), CFG) == []
    far = _branch("D", [(40, -20), (10, -5), (-8, 0), (0, 0)])
    assert G.duplicate_runs(ProcedureChart("apart", (a, far)), CFG) == []


def test_structure_metrics_count_a_shared_leg_once():
    a = _branch("A", [(40, 20), (10, 5), (-8, 0), (0, 0)])
    b = ChartBranch("B", "NE", (WaypointNode(40, -20, "IF"), *a.nodes[1:]), runway="36L")
    m = G.structure_metrics(ProcedureChart("y", (a, b)))
    legs = math.hypot(30, 15) + math.hypot(30, 25)
    tail = math.hypot(18, 5) + 8
    assert m["itinerary_nm"] == pytest.approx(legs + 2 * tail)
    assert m["edge_nm"] == pytest.approx(legs + tail)
    assert m["edges"] == 4
    assert m["shared_fixes"] == 1  # the merge fix; JOIN and FAF are shared by construction
    assert m["duplicate_runs"] == 0


def test_crossing_sites_group_repeated_findings():
    msgs = (
        "crossing_altitude: A: A x B cross at (-6.3, -0.7) NM with 3 ft separation",
        "crossing_altitude: A: A x C cross at (-6.4, -0.6) NM with 3 ft separation",
        "crossing_altitude: B: B x C cross at (-7.8, 3.1) NM with 233 ft separation",
        "keep_out: A: something else",
    )
    sites = G.crossing_sites(ProcedureChart("c", (), validation=msgs))
    assert [n for _, _, n in sites] == [1, 2]


def test_topology_signature_ignores_branch_order():
    a = _branch("A", [(40, 20), (10, 5), (-8, 0), (0, 0)])
    b = _branch("B", [(40, -20), (10, -5), (-8, 0), (0, 0)])
    assert G.topology_signature(ProcedureChart("x", (a, b))) == G.topology_signature(
        ProcedureChart("x", (b, a))
    )
    moved = _branch("B", [(40, -20), (10, -5.5), (-8, 0), (0, 0)])
    assert G.topology_signature(ProcedureChart("x", (a, b))) != G.topology_signature(
        ProcedureChart("x", (a, moved))
    )


# --- delay elements -----------------------------------------------------------------------------


def test_trombone_variants_extend_a_downwind_route_monotonically():
    base = G._assemble(NE, (), RWYS["35C"], 4.0, RADIUS)
    assert math.degrees(G._rf_sweep_rad(base)) >= CFG.trombone_min_sweep_deg
    vs = G.trombone_variants(base, RWYS["35C"], 4.0, RADIUS, 16.0, CFG, ENV, "NE_35C")
    extras = [v.extra_nm for v in vs]
    assert len(vs) == CFG.stretch_steps and extras == sorted(extras)
    assert extras[-1] == pytest.approx(16.0, abs=1.0)
    for v in vs:
        assert v.kind == "trombone" and v.nodes[0] == base[0]
        assert (v.nodes[-1].x_nm, v.nodes[-1].y_nm) == pytest.approx((base[-1].x_nm, base[-1].y_nm))


def test_dogleg_variants_of_one_trunk_share_their_offset_fixes():
    routes = _fan(SE)
    lead = routes["35R"]
    d_max = G.dogleg_offset_nm(lead, RWYS["35R"], 4.0, RADIUS, 8.0, -1.0, CFG, ENV)
    assert d_max is not None and d_max > 0.0
    fixes = {}
    for r, nodes in routes.items():
        vs = G.dogleg_variants(nodes, RWYS[r], 4.0, RADIUS, 8.0, -1.0, CFG, ENV, f"SE_{r}", d_max=d_max)
        assert vs and [v.extra_nm for v in vs] == sorted(v.extra_nm for v in vs)
        fixes[r] = [
            (round(n.x_nm, 6), round(n.y_nm, 6)) for v in vs for n in v.nodes if n.ident == "S"
        ]
    assert fixes["36L"] == fixes["35C"] == fixes["35R"]
    chart = ProcedureChart(
        "se",
        tuple(
            ChartBranch(
                f"SE_{r}", "SE", tuple(n), runway=r,
                stretch=tuple(
                    G.dogleg_variants(n, RWYS[r], 4.0, RADIUS, 8.0, -1.0, CFG, ENV, f"SE_{r}", d_max=d_max)
                ),
            )
            for r, n in routes.items()
        ),
    )
    groups = G.delay_element_groups(chart)
    assert len(groups) == 1 and len(next(iter(groups.values()))) == 3
    assert G.structure_metrics(chart)["delay_elements"] == 1


def test_hold_is_a_closed_racetrack_at_a_fix_on_the_first_leg():
    base = G._assemble(NE, (), RWYS["35C"], 4.0, RADIUS)
    (v,) = G.hold_variants(base, 2.9, CFG, ENV, "NE_35C")
    idents = [n.ident for n in v.nodes]
    hf, hr = v.nodes[idents.index("HF")], v.nodes[idents.index("HR")]
    assert (hf.x_nm, hf.y_nm) == pytest.approx((hr.x_nm, hr.y_nm))
    assert v.extra_nm == pytest.approx(2 * math.pi * 2.9 + 2 * CFG.hold_outbound_nm)
    assert G._route_length(v.nodes) - G._route_length(base) == pytest.approx(v.extra_nm, abs=1e-6)
    assert v.nodes[idents.index("HR") + 1 :] == tuple(base[1:])


def test_stretch_variant_is_offered_as_a_chart_lever():
    base = G._assemble(NE, (), RWYS["35C"], 4.0, RADIUS)
    vs = G.trombone_variants(base, RWYS["35C"], 4.0, RADIUS, 12.0, CFG, ENV, "NE_35C")
    br = ChartBranch("NE_35C", "NE", tuple(base), runway="35C", stretch=tuple(vs))
    fl = ArrivalFlight("F1", "NE", 0.0, NE[0] + 1.0, NE[1], 12_000.0, 250.0, runway="35C")
    levers = chart_levers_for_flight(
        fl, [br], ChartSequencerConfig(turn_in_mode="turn_in_node"), runway=RWYS["35C"]
    )
    stretch = {lv.stretch_ident for lv, _ in levers if lv.kind == "stretch"}
    assert stretch == {v.ident for v in vs}
    assert all(lv.stretch_kind == "trombone" for lv, _ in levers if lv.kind == "stretch")
    assert any(lv.kind == "full" for lv, _ in levers)


def test_turn_on_tiers_alternate_and_separate_neighbouring_runways():
    tiers = G.runway_tiers(ENV)
    assert tiers == {"36L": 0, "35C": 1, "35R": 0}  # the middle runway is the high side
    lo = G.apply_turn_on_tier(G._assemble(NE, (), RWYS["36L"], 4.0, RADIUS), 0, 1000.0, CFG)
    hi = G.apply_turn_on_tier(G._assemble(NE, (), RWYS["35C"], 4.0, RADIUS), 1, 1000.0, CFG)
    assert lo[0].alt_max_ft is None and hi[0].alt_min_ft is None  # entry is free
    assert lo[-1].alt_max_ft is None and hi[-1].alt_min_ft is None  # the FAF gate rules there
    assert lo[-2].alt_max_ft == CFG.tier_join_ceiling_ft
    assert hi[-2].alt_min_ft == CFG.tier_join_ceiling_ft + 1000.0 + CFG.tier_margin_ft
    # windows rise upstream and stay a separation minimum apart at equal track distance
    assert lo[1].alt_max_ft > lo[-2].alt_max_ft and hi[1].alt_min_ft > hi[-2].alt_min_ft
    assert hi[1].alt_min_ft <= CFG.tier_max_floor_ft
    single = make_kdfw_env(("36L",), cell_nm=2.0)
    assert set(G.runway_tiers(single).values()) <= {0}


# --- replay gating ------------------------------------------------------------------------------


def _gate_fixture():
    def var(bid, kind, y):
        nodes = (WaypointNode(40, y, "IF"), WaypointNode(10, y / 4), WaypointNode(-14, y / 8), WaypointNode(0, 0))
        return StretchVariant(f"{bid}:X1", kind, 1.0, nodes, 3.0)

    brs = tuple(
        _branch(bid, [(40, y), (10, y / 4), (-8, 0), (0, 0)], entry=e, stretch=[var(bid, "trombone", y)], support=s)
        for bid, y, e, s in (("NEED", 20, "NW", 9), ("NICE", -20, "NE", 5), ("IDLE", 30, "NW", 1))
    )
    waves = [
        ArrivalWave(f"W{i}", (ArrivalFlight(f"F{i}", "NW", 0.0, 40.0, 20.0, 12_000.0, 250.0, runway="36L"),))
        for i in range(2)
    ]
    return ProcedureChart("g", brs), waves


def test_gate_keeps_needed_elements_and_prunes_unused_or_cheap_ones():
    chart, waves = _gate_fixture()

    def solve(wave, ch, env, sim, config):
        has = {b.branch_id: bool(b.stretch) for b in ch.branches}
        lever = lambda bid: SimpleNamespace(kind="stretch", branch_id=bid, stretch_kind="trombone")  # noqa: E731
        levers = {f"{wave.wave_id}a": lever("NEED")} if has["NEED"] else {}
        if has["NICE"]:
            levers[f"{wave.wave_id}b"] = lever("NICE")
        return SimpleNamespace(
            chart_only_feasible=has["NEED"], j_ops=100.0 if has["NICE"] else 103.0, assigned_levers=levers
        )

    args = (chart, waves, ENV, None)
    kw = {"solve": solve, "hold_radius_nm": 2.9}
    out, log = G.gate_delay_elements(*args, CFG, ChartSequencerConfig(), **kw)
    assert all(b.stretch for b in out.branches) and log == []  # pruning is opt-in
    prune = dataclasses.replace(CFG, prune_delay_elements=True)
    out, log = G.gate_delay_elements(*args, prune, ChartSequencerConfig(), **kw)
    kept = {b.branch_id for b in out.branches if b.stretch}
    assert kept == {"NEED"}
    reasons = {p.branch_id: (p.pruned, p.reason) for p in log}
    assert reasons["IDLE:trombone"][0] and "not flown" in reasons["IDLE:trombone"][1]
    assert reasons["NICE:trombone"][0] and "+3.0%" in reasons["NICE:trombone"][1]
    assert not reasons["NEED:trombone"][0] and "chart-infeasible" in reasons["NEED:trombone"][1]


def test_trombones_of_feeders_that_merged_upstream_are_one_element():
    base = G._assemble(NE, (), RWYS["35C"], 4.0, RADIUS)
    gate, tan = base[0], base[1]
    mid = WaypointNode(0.5 * (gate.x_nm + tan.x_nm), 0.5 * (gate.y_nm + tan.y_nm), ident="M")
    hdg = math.atan2(tan.y_nm - gate.y_nm, tan.x_nm - gate.x_nm) + math.radians(20.0)
    other = WaypointNode(mid.x_nm - 14.0 * math.cos(hdg), mid.y_nm - 14.0 * math.sin(hdg), "IF")
    brs = []
    for bid, nodes in (("NE_35C_R0", [gate, mid, *base[1:]]), ("NE_35C_R1", [other, mid, *base[1:]])):
        vs = G.trombone_variants(nodes, RWYS["35C"], 4.0, RADIUS, 12.0, CFG, ENV, bid)
        brs.append(ChartBranch(bid, "NE", tuple(nodes), runway="35C", stretch=tuple(vs)))
    groups = G.delay_element_groups(ProcedureChart("t", tuple(brs)))
    assert list(groups) == ["NE_35C_R0+NE_35C_R1:trombone"]


def test_gate_publishes_a_hold_only_where_it_recovers_a_wave():
    chart, waves = _gate_fixture()
    chart = dataclasses.replace(
        chart, branches=tuple(dataclasses.replace(b, stretch=()) for b in chart.branches)
    )

    def solve(wave, ch, env, sim, config):
        held = {b.branch_id for b in ch.branches if any(v.kind == "hold" for v in b.stretch)}
        ok = wave.wave_id == "W0" or "NEED" in held
        levers = {}
        if wave.wave_id == "W1" and "NEED" in held:
            levers["F1"] = SimpleNamespace(kind="stretch", branch_id="NEED", stretch_kind="hold")
        return SimpleNamespace(
            chart_only_feasible=ok, j_ops=100.0, assigned_levers=levers,
            feasibility=SimpleNamespace(reasons=("no slot",)),
        )

    out, log = G.gate_delay_elements(
        chart, waves, ENV, None, CFG, ChartSequencerConfig(), solve=solve, hold_radius_nm=2.9
    )
    holds = {b.branch_id for b in out.branches if any(v.kind == "hold" for v in b.stretch)}
    assert holds == {"NEED"}  # IDLE shares the failing stream but its hold is never flown
    assert {p.branch_id: p.pruned for p in log} == {"NEED:hold": False, "IDLE:hold": True}


# --- stretch legs fitted to Phase 1 evidence -------------------------------------------------------

NW, NW2 = (27.9, 25.8), (34.9, 14.9)
WEST_DOWNWIND = (-8.0, 20.5)  # where the delayed NW tracks of the KDFW north triple turn in


def test_delay_apex_is_the_corner_of_a_stretched_track():
    direct = G.sample_route(_line((30.0, 0.0), (0.0, 0.0)), 0.5)
    apex, dev, extra = G.delay_apex(np.array([(30.0, 0.0), (15.0, 8.0), (0.0, 0.0)]), direct)
    assert apex == (15.0, 8.0) and dev == pytest.approx(8.0)
    assert extra == pytest.approx(2 * math.hypot(15.0, 8.0) - 30.0)


def test_stretch_leg_clusters_group_delay_by_bearing_and_need_concentrated_evidence():
    south = [((-8.0 - k, 20.3), 15.0) for k in range(4)]
    west = [((10.0, 35.0 + 0.3 * k), 14.0) for k in range(2)]
    ((bearing, reach, share),) = G.stretch_leg_clusters(NW, south + west, CFG)
    assert math.degrees(bearing) == pytest.approx(-171.5, abs=1.5)
    assert share == pytest.approx(60.0 / 88.0)
    assert 36.0 <= reach <= 39.5  # weighted median distance of the members
    two = dataclasses.replace(CFG, stretch_legs_per_entry=2)
    first, second = G.stretch_leg_clusters(NW, south + west, two)
    assert first[0] == bearing and math.degrees(second[0]) == pytest.approx(152.0, abs=2.0)
    assert G.stretch_leg_clusters(NW, list(reversed(west + south)), two) == [first, second]
    scattered = [
        ((NW[0] + 20.0 * math.cos(a), NW[1] + 20.0 * math.sin(a)), 1.0)
        for a in np.radians([0.0, 60.0, 120.0, 180.0, 240.0, 300.0])
    ]
    assert G.stretch_leg_clusters(NW, scattered, CFG) == []


def _leg_plan(routes, corners):
    weights = {r: 1.0 for r in routes}
    after = tuple(
        {r: tuple(v) for r, v in G._prefix_tree(c, weights, RWYS, S_JOIN, RADIUS, CFG).items()}
        for c in corners
    )
    return G.StretchLegPlan("leg", (), tuple(corners), after)


def test_stretch_leg_is_one_line_with_turn_in_points_shared_by_the_runways():
    routes = _fan(NW)
    lead = routes["36L"]
    corners = G.stretch_leg_stations(
        NW, WEST_DOWNWIND, G._route_length(lead), RWYS["36L"], 4.0, RADIUS, 16.0, CFG, ENV
    )
    assert len(corners) == CFG.stretch_steps
    line = math.atan2(WEST_DOWNWIND[1] - NW[1], WEST_DOWNWIND[0] - NW[0])
    reach = [G._dist(NW, c) for c in corners]
    assert reach == sorted(reach)
    for c in corners:
        assert math.atan2(c[1] - NW[1], c[0] - NW[0]) == pytest.approx(line)
    plan = _leg_plan(routes, corners)
    brs = []
    for r, nodes in routes.items():
        vs = G.stretch_leg_variants(nodes, plan, RWYS[r], 4.0, RADIUS, CFG, ENV, f"NW_{r}")
        assert len(vs) == CFG.stretch_steps and all(v.kind == "leg" for v in vs)
        assert [v.extra_nm for v in vs] == sorted(v.extra_nm for v in vs)
        for v in vs:  # every variant leaves the gate along the same charted line
            a, c = v.nodes[0], v.nodes[1]
            assert math.atan2(c.y_nm - a.y_nm, c.x_nm - a.x_nm) == pytest.approx(line)
        brs.append(ChartBranch(f"NW_{r}", "NW", tuple(nodes), runway=r, stretch=tuple(vs)))
    lead_extras = [v.extra_nm for v in brs[list(routes).index("36L")].stretch]
    assert lead_extras == pytest.approx([4.0, 8.0, 12.0, 16.0], abs=1.0)
    groups = G.delay_element_groups(ProcedureChart("nw", tuple(brs)))
    assert len(groups) == 1 and next(iter(groups)).endswith(":leg")
    assert len(next(iter(groups.values()))) == 3


def test_stretch_leg_far_off_the_base_course_starts_with_a_charted_turn():
    base = G._assemble(NW, (), RWYS["36L"], 4.0, RADIUS)
    course = math.atan2(base[1].y_nm - base[0].y_nm, base[1].x_nm - base[0].x_nm)
    off = course - math.radians(55.0)
    corner = (NW[0] + 20.0 * math.cos(off), NW[1] + 20.0 * math.sin(off))
    args = (NW, [corner], 0, RWYS["36L"], 4.0, RADIUS, CFG, ENV)
    plain = G._stretch_leg_route(*args)
    turned = G._stretch_leg_route(*args, course)
    assert plain is not None and plain[1].kind == "TF"
    assert turned is not None and turned[1].kind == "RF" and turned[1].ident.startswith("OUT")
    near = course - math.radians(20.0)
    corner = (NW[0] + 20.0 * math.cos(near), NW[1] + 20.0 * math.sin(near))
    assert G._stretch_leg_route(NW, [corner], 0, RWYS["36L"], 4.0, RADIUS, CFG, ENV, course)[1].kind == "TF"


def test_secondary_gate_merges_onto_the_stretch_leg_of_its_entry_fix():
    m = G.stretch_leg_merge(NW2, NW, WEST_DOWNWIND, CFG)
    assert m is not None
    line = math.atan2(WEST_DOWNWIND[1] - NW[1], WEST_DOWNWIND[0] - NW[0])
    assert math.atan2(m[1] - NW[1], m[0] - NW[0]) == pytest.approx(line)
    turn = G._angle_deg(math.atan2(m[1] - NW2[1], m[0] - NW2[0]), line)
    assert CFG.merge_turn_deg[0] <= turn <= CFG.merge_turn_deg[1]
    routes = _fan(NW2)
    corners = [c for c in G.stretch_leg_stations(
        NW, WEST_DOWNWIND, G._route_length(_fan(NW)["36L"]), RWYS["36L"], 4.0, RADIUS, 16.0, CFG, ENV
    ) if G._dist(NW, c) >= G._dist(NW, m) + CFG.min_leg_nm]
    plan = dataclasses.replace(_leg_plan(routes, corners), lead_in=(m,))
    vs = G.stretch_leg_variants(routes["36L"], plan, RWYS["36L"], 4.0, RADIUS, CFG, ENV, "NW_36L_R1")
    assert vs and all(v.nodes[0].x_nm == NW2[0] for v in vs)


def test_gate_publishes_a_fallback_element_only_where_it_recovers_a_wave():
    chart, waves = _gate_fixture()

    def fb(bid, y):
        nodes = (WaypointNode(40, y, "IF"), WaypointNode(20, y), WaypointNode(-8, 0), WaypointNode(0, 0))
        return (StretchVariant(f"{bid}:D1", "dogleg", 1.0, nodes, 4.0),)

    fallback = {"NEED": fb("NEED", 20), "IDLE": fb("IDLE", 30), "NICE": fb("NICE", -20)}

    def solve(wave, ch, env, sim, config):
        dog = {b.branch_id for b in ch.branches if any(v.kind == "dogleg" for v in b.stretch)}
        ok = wave.wave_id == "W0" or "NEED" in dog
        levers = {}
        if wave.wave_id == "W1" and "NEED" in dog:
            levers["F1"] = SimpleNamespace(kind="stretch", branch_id="NEED", stretch_kind="dogleg")
        return SimpleNamespace(
            chart_only_feasible=ok, j_ops=100.0, assigned_levers=levers,
            feasibility=SimpleNamespace(reasons=("no slot",)),
        )

    out, log = G.gate_delay_elements(
        chart, waves, ENV, None, CFG, ChartSequencerConfig(), solve=solve, hold_radius_nm=2.9,
        fallback=fallback,
    )
    kinds = {b.branch_id: sorted(v.kind for v in b.stretch) for b in out.branches}
    assert kinds == {"NEED": ["dogleg", "trombone"], "NICE": ["trombone"], "IDLE": ["trombone"]}
    # NICE is not on a stream of the incomplete wave, so its fallback is never tried
    assert {p.branch_id: p.pruned for p in log} == {"NEED:dogleg": False, "IDLE:dogleg": True}
