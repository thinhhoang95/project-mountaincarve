"""On-disk run recorder read by the monitoring dashboard.

Layout of one monitored run (``run_dir``)::

    manifest.json            run metadata, environment, configs, planned schedule, status
    events.jsonl             append-only event stream (one JSON object per line)
    snapshots/iter_NNNN.json full state after outer iteration NNNN (fields, waves, topology)
    snapshots/chart_<label>.json   Phase 2 charts logged with ``log_chart``

Files are written atomically (``*.tmp`` then rename) except ``events.jsonl``, which is
appended and flushed line by line; readers only consume complete lines.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import subprocess
import threading
import time
import traceback
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import numpy as np
from numpy.typing import NDArray

from mountaincarve.env import ArrivalWave, TmaEnvironment
from mountaincarve.monitor.serialize import (
    MAX_TRAJ_POINTS,
    chart_view,
    clean,
    encode_array,
    env_view,
    topology_view,
    wave_bank_view,
    wave_solution_view,
)
from mountaincarve.outer.observer import Phase1Observer
from mountaincarve.penalty import GaussianSmoother, PenaltyParams, mm_weights

SCHEMA = "mountaincarve.monitor/1"


def _now_iso() -> str:
    return dt.datetime.now(dt.UTC).isoformat(timespec="seconds")


def _git_commit(start: Path) -> str | None:
    try:
        out = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=start,
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        return out.stdout.strip() or None
    except Exception:  # noqa: BLE001
        return None


def _write_json_atomic(path: Path, obj: Any) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(clean(obj), separators=(",", ":")), encoding="utf-8")
    for _ in range(20):  # Windows: a reader may hold the target open for a moment
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            time.sleep(0.05)
    os.replace(tmp, path)


class RunRecorder(Phase1Observer):
    """Phase 1 observer that streams telemetry to ``run_dir`` for the dashboard.

    Use as a context manager so a crash marks the run ``failed``::

        with RunRecorder(out_dir / "monitor" / "phase1", name="phase1", sim=sim) as rec:
            res = run_phase1(waves, env, sim, observer=rec)
            rec.log_chart(extract_chart(res, env, sim), "extracted")
    """

    def __init__(
        self,
        run_dir: Path | str,
        *,
        name: str | None = None,
        sim: Any = None,
        meta: Mapping[str, Any] | None = None,
        max_traj_points: int = MAX_TRAJ_POINTS,
    ) -> None:
        self.run_dir = Path(run_dir)
        self.snap_dir = self.run_dir / "snapshots"
        self.snap_dir.mkdir(parents=True, exist_ok=True)
        self.name = name or self.run_dir.name
        self.sim = sim
        self.max_traj_points = max_traj_points
        self._lock = threading.Lock()
        self._t0 = time.time()
        self._env: TmaEnvironment | None = None
        self._waves: dict[str, ArrivalWave] = {}
        self._iter_weights: NDArray[np.float64] | None = None
        self._iter_t0 = self._t0
        self._n_solves = 0
        self._n_sim_calls = 0
        self._snapshots: list[str] = []
        self._events = open(self.run_dir / "events.jsonl", "a", encoding="utf-8")  # noqa: SIM115
        self.manifest: dict[str, Any] = {
            "schema": SCHEMA,
            "name": self.name,
            "status": "starting",
            "created": _now_iso(),
            "updated": _now_iso(),
            "pid": os.getpid(),
            "git_commit": _git_commit(Path(__file__).parent),
            "meta": clean(dict(meta or {})),
            "snapshots": [],
        }
        self._write_manifest()

    # ------------------------------------------------------------------ plumbing
    def _write_manifest(self) -> None:
        self.manifest["updated"] = _now_iso()
        self.manifest["snapshots"] = list(self._snapshots)
        _write_json_atomic(self.run_dir / "manifest.json", self.manifest)

    def emit(self, kind: str, **data: Any) -> None:
        now = time.time()
        ev = {"kind": kind, "t": round(now, 3), "elapsed_s": round(now - self._t0, 2)}
        ev.update(data)
        line = json.dumps(clean(ev), separators=(",", ":"))
        with self._lock:
            self._events.write(line + "\n")
            self._events.flush()

    def _nominals(self, wave: ArrivalWave) -> dict[str, float] | None:
        if self.sim is None:
            return None
        try:
            return {fid: info.t_nom_s for fid, info in self.sim.get_wave_nominals(wave).items()}
        except Exception:  # noqa: BLE001 - monitoring must never break the run
            return None

    def _wave_view(self, wave: ArrivalWave, sol: Any) -> dict[str, Any]:
        return wave_solution_view(
            wave, sol, self._nominals(wave), max_traj_points=self.max_traj_points
        )

    # ------------------------------------------------------------------ hooks
    def on_run_start(self, waves, env, config, seq_config, schedule) -> None:  # type: ignore[override]
        self._env = env
        self._waves = {w.wave_id: w for w in waves}
        cfg = clean(config)
        mm_iters = int(getattr(config, "mm_iters", 0))
        planned = [clean(s) for s in schedule]
        n_ex = len(planned)
        for k in range(mm_iters):
            planned.append(
                {
                    "iteration": n_ex + k,
                    "stage": "mm",
                    "lam": getattr(config, "lam_final", None),
                    "alpha": getattr(config, "alpha_final", None),
                    "eps": getattr(config, "eps_final", None),
                    "sigma_nm": getattr(config, "mm_sigma_nm", None),
                    "eta": None,
                    "batch_size": len(waves),
                }
            )
        self.manifest.update(
            status="running",
            env=env_view(env),
            phase1_config=cfg,
            sequencer_config=clean(seq_config),
            schedule=planned,
            waves=wave_bank_view(waves),
        )
        self._write_manifest()
        self.emit("run_start", n_waves=len(waves), n_planned_iters=len(planned))

    def on_iteration_start(self, iteration, stage, params, weights, wave_ids) -> None:  # type: ignore[override]
        self._iter_weights = None if weights is None else np.array(weights, copy=True)
        self._iter_t0 = time.time()
        self.emit(
            "iteration_start",
            iteration=iteration,
            stage=stage,
            params=dict(params),
            wave_ids=list(wave_ids),
        )

    def on_wave_solved(self, iteration, stage, wave, solution, *, accepted) -> None:  # type: ignore[override]
        self._n_solves += 1
        self._n_sim_calls += int(getattr(solution, "n_sim_calls", 0))
        try:
            view = self._wave_view(wave, solution)
        except Exception as exc:  # noqa: BLE001
            view = {"wave_id": wave.wave_id, "error": repr(exc)}
        self.emit(
            "wave_solved",
            iteration=iteration,
            stage=stage,
            accepted=accepted,
            n_solves=self._n_solves,
            n_sim_calls_total=self._n_sim_calls,
            wave=view,
        )

    def on_iteration_end(self, record, rho, weights, solutions) -> None:  # type: ignore[override]
        rec = clean(record)
        it = int(rec.get("iteration", len(self._snapshots)))
        env = self._env
        w_used = self._iter_weights if weights is None else weights
        w_next = None
        if env is not None:
            try:
                lam = float(rec.get("lam") or 0.0)
                if lam > 0.0:
                    p = PenaltyParams(lam=lam, alpha=float(rec["alpha"]), eps=float(rec["eps"]))
                    sig = float(rec.get("sigma_nm") or 0.0)
                    g = GaussianSmoother(sig / env.grid.cell_nm) if sig > 0.0 else None
                    w_next = mm_weights(np.asarray(rho), p, g)
            except Exception:  # noqa: BLE001
                w_next = None
        waves_out: dict[str, Any] = {}
        feas_trajs = []
        for wid, sol in solutions.items():
            wave = self._waves.get(wid)
            if wave is None:
                continue
            try:
                waves_out[wid] = self._wave_view(wave, sol)
            except Exception as exc:  # noqa: BLE001
                waves_out[wid] = {"wave_id": wid, "error": repr(exc)}
            if sol.feasible:
                feas_trajs.extend(sol.trajectories.values())
        snap = {
            "iteration": it,
            "stage": rec.get("stage"),
            "record": rec,
            "wall_s": round(time.time() - self._iter_t0, 2),
            "elapsed_s": round(time.time() - self._t0, 2),
            "fields": {
                "rho": encode_array(rho),
                "w_used": encode_array(w_used),
                "w_next": encode_array(w_next),
            },
            "waves": waves_out,
            "topology": topology_view(feas_trajs, env.grid) if env is not None else None,
        }
        name = f"iter_{it:04d}.json"
        _write_json_atomic(self.snap_dir / name, snap)
        if name not in self._snapshots:
            self._snapshots.append(name)
        self._write_manifest()
        self.emit("iteration_end", iteration=it, stage=rec.get("stage"), record=rec, snapshot=name)

    def on_run_end(self, result) -> None:  # type: ignore[override]
        summary = {
            "feasible_wave_ids": list(getattr(result, "feasible_wave_ids", ())),
            "infeasible_wave_ids": list(getattr(result, "infeasible_wave_ids", ())),
            "excluded_wave_ids": list(getattr(result, "excluded_wave_ids", ())),
            "mm_status": getattr(result, "mm_status", None),
            "mm_objective_monotone": getattr(result, "mm_objective_monotone", None),
            "mm_objectives": list(getattr(result, "mm_objectives", ())),
            "final_params": clean(getattr(result, "final_params", None)),
        }
        self.manifest["phase1_result"] = clean(summary)
        self.manifest["status"] = "phase1_done"
        self._write_manifest()
        self.emit("run_end", **summary)

    # ------------------------------------------------------------------ extras
    def log_chart(self, chart: Any, label: str) -> None:
        """Record a Phase 2 ``ProcedureChart`` (extracted / polished / hand-designed)."""
        safe = re.sub(r"[^\w.-]+", "_", label)
        name = f"chart_{safe}.json"
        _write_json_atomic(self.snap_dir / name, {"label": label, "chart": chart_view(chart)})
        charts = self.manifest.setdefault("charts", [])
        if not any(c["file"] == name for c in charts):
            charts.append({"label": label, "file": name, "branch_count": chart.branch_count})
        self._write_manifest()
        self.emit("chart", label=label, file=name, branch_count=chart.branch_count)

    def log_table(self, title: str, rows: Sequence[Mapping[str, Any]] | Sequence[Any]) -> None:
        """Record a result table (e.g. ``PolicySummary`` rows) shown in the dashboard."""
        tables = self.manifest.setdefault("tables", [])
        tables[:] = [t for t in tables if t["title"] != title]
        tables.append({"title": title, "rows": clean(list(rows))})
        self._write_manifest()
        self.emit("table", title=title, n_rows=len(rows))

    def note(self, text: str, level: str = "info") -> None:
        self.emit("note", level=level, text=text)

    def set_status(self, status: str) -> None:
        self.manifest["status"] = status
        self._write_manifest()
        self.emit("status", status=status)

    def close(self, status: str = "finished") -> None:
        if self._events.closed:
            return
        self.manifest["status"] = status
        self.manifest["wall_s"] = round(time.time() - self._t0, 2)
        self._write_manifest()
        self.emit("status", status=status)
        self._events.close()

    def __enter__(self) -> RunRecorder:
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        if exc is not None:
            try:
                self.manifest["error"] = "".join(traceback.format_exception(exc_type, exc, tb))[
                    -4000:
                ]
                self.emit("error", text=repr(exc))
            finally:
                self.close("failed" if not isinstance(exc, KeyboardInterrupt) else "interrupted")
        else:
            self.close("finished")

