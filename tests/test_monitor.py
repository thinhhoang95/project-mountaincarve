"""Monitor recorder + HTTP API, driven by a fake Phase 1 run (no strangetide needed)."""

from __future__ import annotations

import base64
import json
import threading
import urllib.request
from http.server import ThreadingHTTPServer
from types import SimpleNamespace

import numpy as np

from mountaincarve.env import (
    ArrivalFlight,
    ArrivalWave,
    FafGate,
    FeasibilityReport,
    KeepOutZone,
    OpsCostWeights,
    Trajectory4D,
)
from mountaincarve.grid import Grid3D
from mountaincarve.inner.grammar import EditChain, Speed, Vector
from mountaincarve.inner.sequencer import WaveSolution
from mountaincarve.monitor import RunRecorder
from mountaincarve.monitor.serialize import chain_view, topology_view
from mountaincarve.monitor.server import RunIndex, make_handler, read_events
from mountaincarve.outer.schedule import AnnealStep, Phase1Config


def _env() -> SimpleNamespace:
    grid = Grid3D(x0=-30.0, y0=-20.0, cell_nm=2.0, nx=20, ny=20, z_edges=(0.0, 4000.0, 8000.0))
    return SimpleNamespace(
        name="fake",
        frame=SimpleNamespace(runway_heading_deg=176.0, faf_dist_nm=5.0),
        grid=grid,
        faf_gate=FafGate(),
        keep_outs=(KeepOutZone("ko", ((5.0, 5.0), (5.0, 9.0), (9.0, 9.0))),),
        cost_weights=OpsCostWeights(),
        vertical_sep_ft=1000.0,
        wake_time_sep_s={("M", "M"): 85.0},
        wake_horiz_sep_nm={("M", "M"): 3.0},
    )


def _wave(wid: str) -> ArrivalWave:
    fl = tuple(
        ArrivalFlight(
            f"{wid}-f{i}", "NW" if i % 2 else "SW", 60.0 * i, -25.0, -15.0 + i, 7000.0, 250.0
        )
        for i in range(3)
    )
    return ArrivalWave(wid, fl, kind="burst" if wid.endswith("b") else "nominal")


def _solution(wave: ArrivalWave, grid: Grid3D, feasible: bool = True) -> WaveSolution:
    trajs, chains = {}, {}
    drho = grid.zeros()
    for i, f in enumerate(wave.flights):
        n = 400
        x = np.linspace(f.entry_x_nm, 0.0, n)
        y = np.linspace(f.entry_y_nm, 0.0, n)
        z = np.linspace(f.entry_alt_ft, 3000.0, n)
        xyz = np.stack([x, y, z], axis=1)
        trajs[f.flight_id] = Trajectory4D(
            f.flight_id,
            np.linspace(0, 600, n) + 90 * i,
            xyz,
            np.full(n, 200.0),
            300.0,
            600.0 + 90 * i,
            1,
        )
        chains[f.flight_id] = EditChain(tokens=(Speed(0.0, 220.0), Vector(30.0, 30.0, 6.0)))
        drho += grid.occupancy(xyz)
    rep = FeasibilityReport(feasible=feasible, reasons=() if feasible else ("x: gate",))
    return WaveSolution(
        wave.wave_id, feasible, trajs, chains, rep, 1000.0, drho, 1010.0,
        tuple(f.flight_id for f in wave.flights), n_sim_calls=12,
    )


def _fake_run(run_dir):
    env = _env()
    waves = [_wave("w1"), _wave("w2b")]
    cfg = Phase1Config(explore_iters=1, mm_iters=1)
    sched = [AnnealStep(0, "explore_A", 0.0, 0.85, 0.5, 4.0, 0.4, 2)]
    with RunRecorder(run_dir, name="fake run", meta={"note": "test"}) as rec:
        rec.on_run_start(waves, env, cfg, SimpleNamespace(beam_width=2), sched)
        rec.on_iteration_start(0, "explore_A", {"lam": 0.0}, env.grid.zeros(), ["w1", "w2b"])
        sols = {}
        for w in waves:
            s = _solution(w, env.grid, feasible=w.wave_id == "w1")
            sols[w.wave_id] = s
            rec.on_wave_solved(0, "explore_A", w, s, accepted=s.feasible)
        rho = sols["w1"].drho
        record = SimpleNamespace(
            iteration=0, stage="mm", lam=10.0, alpha=0.5, eps=0.05, sigma_nm=0.0,
            total_objective=float("inf"),
        )
        rec.on_iteration_end(record, rho, None, sols)
        rec.on_run_end(SimpleNamespace(feasible_wave_ids=("w1",), mm_objective_monotone=None))
    return env


def test_chain_view_text() -> None:
    v = chain_view(EditChain(tokens=(Speed(0.0, 210.0),)))
    assert v["n_tokens"] == 1 and v["text"].startswith("SPD 210kt@0s") and "JOIN" in v["text"]
    assert chain_view(None)["text"] == "-"


def test_topology_counts_transitions() -> None:
    g = Grid3D(x0=0.0, y0=0.0, cell_nm=1.0, nx=4, ny=1, z_edges=(0.0, 10000.0))
    xyz = np.array([[0.5, 0.5, 5000.0], [3.5, 0.5, 5000.0]])
    xyz = np.linspace(xyz[0], xyz[1], 20)
    tr = SimpleNamespace(xyz=xyz)
    topo = topology_view([tr, tr], g)
    assert topo["n_edges_total"] == 3
    assert all(e[6] == 2 for e in topo["edges"])


def test_recorder_writes_manifest_events_snapshot(tmp_path) -> None:
    env = _fake_run(tmp_path / "run")
    d = tmp_path / "run"
    m = json.loads((d / "manifest.json").read_text(encoding="utf-8"))
    assert m["status"] == "finished"
    assert m["snapshots"] == ["iter_0000.json"]
    assert [w["wave_id"] for w in m["waves"]] == ["w1", "w2b"]
    assert len(m["schedule"]) == 2 and m["schedule"][1]["stage"] == "mm"  # explore + planned mm
    kinds = [json.loads(line)["kind"] for line in (d / "events.jsonl").read_text().splitlines()]
    assert kinds[:4] == ["run_start", "iteration_start", "wave_solved", "wave_solved"]
    assert "iteration_end" in kinds and kinds[-1] == "status"
    snap = json.loads((d / "snapshots" / "iter_0000.json").read_text(encoding="utf-8"))
    assert snap["record"]["total_objective"] is None  # inf -> null
    rho = np.frombuffer(base64.b64decode(snap["fields"]["rho"]["b64"]), dtype="<f4")
    assert rho.size == int(np.prod(env.grid.shape)) and rho.sum() > 0
    assert snap["fields"]["w_next"] is not None  # recomputed from record params
    w1 = snap["waves"]["w1"]
    assert w1["feasible"] and abs(w1["toll"] - 10.0) < 1e-9
    assert len(w1["flights"][0]["traj"]["x"]) <= 160
    assert snap["waves"]["w2b"]["reasons"] == ["x: gate"]
    assert snap["topology"]["n_trajectories"] == 3


def test_read_events_only_complete_lines(tmp_path) -> None:
    p = tmp_path / "events.jsonl"
    p.write_text('{"kind":"a"}\n{"kind":"b"}\n{"kind":"c', encoding="utf-8")
    out = read_events(p, 0)
    assert [e["kind"] for e in out["events"]] == ["a", "b"]
    assert read_events(p, out["offset"])["events"] == []


def test_http_api(tmp_path) -> None:
    _fake_run(tmp_path / "batch" / "monitor" / "phase1")
    srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(RunIndex(tmp_path)))
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        def get(path):
            with urllib.request.urlopen(base + path, timeout=5) as r:
                return r.read()

        runs = json.loads(get("/api/runs"))["runs"]
        assert [r["id"] for r in runs] == ["batch/monitor/phase1"]
        rid = "batch%2Fmonitor%2Fphase1"
        assert json.loads(get(f"/api/manifest?run={rid}"))["name"] == "fake run"
        ev = json.loads(get(f"/api/events?run={rid}&offset=0"))
        assert ev["events"][0]["kind"] == "run_start" and ev["offset"] > 0
        assert json.loads(get(f"/api/snapshot?run={rid}&name=iter_0000.json"))["iteration"] == 0
        assert b"Mountaincarve Monitor" in get("/")
        assert b"smallChart" in get("/app.js")
        try:
            get(f"/api/snapshot?run={rid}&name=..%2Fmanifest.json")
            raise AssertionError("path traversal not rejected")
        except urllib.error.HTTPError as e:
            assert e.code == 404
    finally:
        srv.shutdown()
        srv.server_close()
