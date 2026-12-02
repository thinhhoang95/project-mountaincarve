"""JSON-ready views of environments, waves, solutions and charts for the dashboard.

Arrays are sent as little-endian float32 base64 (``{"shape", "b64"}``), non-finite
floats become ``null``, and trajectories are downsampled.
"""

from __future__ import annotations

import base64
import dataclasses
import math
from collections import Counter
from collections.abc import Iterable, Mapping
from typing import Any

import numpy as np
from numpy.typing import NDArray

from mountaincarve.env import ArrivalWave, TmaEnvironment, Trajectory4D
from mountaincarve.grid import Grid3D

MAX_TRAJ_POINTS = 160
MAX_REASONS = 12


def clean(obj: Any) -> Any:
    """Recursively convert to JSON-safe types (dataclasses, numpy, tuples, inf/nan -> None)."""
    if obj is None or isinstance(obj, (bool, str)):
        return obj
    if isinstance(obj, (int, np.integer)):
        return int(obj)
    if isinstance(obj, (float, np.floating)):
        f = float(obj)
        return f if math.isfinite(f) else None
    if dataclasses.is_dataclass(obj) and not isinstance(obj, type):
        return {f.name: clean(getattr(obj, f.name)) for f in dataclasses.fields(obj)}
    if isinstance(obj, Mapping):
        return {_key(k): clean(v) for k, v in obj.items()}
    if isinstance(obj, np.ndarray):
        return clean(obj.tolist())
    if isinstance(obj, (list, tuple, set, frozenset)):
        return [clean(v) for v in obj]
    if hasattr(obj, "__dict__") and not isinstance(obj, type):  # e.g. SimpleNamespace
        return {k: clean(v) for k, v in vars(obj).items() if not k.startswith("_")}
    return repr(obj)


def _key(k: Any) -> str:
    if isinstance(k, tuple):
        return "->".join(str(x) for x in k)
    return str(k)


def encode_array(a: NDArray[np.float64] | None) -> dict[str, Any] | None:
    if a is None:
        return None
    arr = np.nan_to_num(np.asarray(a, dtype=np.float32), nan=0.0, posinf=0.0, neginf=0.0)
    arr = np.ascontiguousarray(arr.astype("<f4"))
    return {"shape": list(arr.shape), "b64": base64.b64encode(arr.tobytes()).decode("ascii")}


def grid_view(g: Grid3D) -> dict[str, Any]:
    return {
        "x0": g.x0,
        "y0": g.y0,
        "cell_nm": g.cell_nm,
        "nx": g.nx,
        "ny": g.ny,
        "nz": g.nz,
        "z_edges": list(g.z_edges),
    }


def env_view(env: TmaEnvironment) -> dict[str, Any]:
    fr = env.frame
    faf_latlon = None
    try:
        faf_latlon = list(fr.to_latlon(0.0, 0.0))
    except Exception:  # noqa: BLE001 - frame backend optional for the view
        pass
    return {
        "name": env.name,
        "runway_heading_deg": float(getattr(fr, "runway_heading_deg", 0.0)),
        "faf_dist_nm": clean(getattr(fr, "faf_dist_nm", None)),
        "faf_latlon": faf_latlon,
        "grid": grid_view(env.grid),
        "faf_gate": clean(env.faf_gate),
        "runways": [clean(r) for r in getattr(env, "runways", ())],
        "independent_parallel_sep_nm": clean(getattr(env, "independent_parallel_sep_nm", None)),
        "keep_outs": [clean(k) for k in env.keep_outs],
        "cost_weights": clean(env.cost_weights),
        "vertical_sep_ft": env.vertical_sep_ft,
        "wake_time_sep_s": {f"{a}{b}": v for (a, b), v in env.wake_time_sep_s.items()},
        "wake_horiz_sep_nm": {f"{a}{b}": v for (a, b), v in env.wake_horiz_sep_nm.items()},
    }


def wave_bank_view(waves: Iterable[ArrivalWave]) -> list[dict[str, Any]]:
    out = []
    for w in waves:
        out.append(
            {
                "wave_id": w.wave_id,
                "kind": w.kind,
                "n_flights": len(w.flights),
                "wind": clean(w.wind),
                "source_meta": clean(w.source_meta),
                "flights": [
                    {
                        "flight_id": f.flight_id,
                        "entry_fix": f.entry_fix,
                        "entry_time_s": f.entry_time_s,
                        "entry_x_nm": f.entry_x_nm,
                        "entry_y_nm": f.entry_y_nm,
                        "entry_alt_ft": f.entry_alt_ft,
                        "entry_cas_kt": f.entry_cas_kt,
                        "wake": f.wake,
                        "aircraft_type": f.aircraft_type,
                        "runway": f.runway,
                    }
                    for f in w.flights
                ],
            }
        )
    return out


def chain_view(chain: Any) -> dict[str, Any]:
    """Edit chain as tokens plus a compact human string, e.g. ``SPD 210@0s | VEC +30°/8nm``."""
    if chain is None:
        return {"text": "-", "tokens": [], "n_tokens": 0}
    toks = []
    parts = []
    for wp in getattr(chain, "structural", ()):
        if hasattr(wp, "x_nm"):
            toks.append({"kind": "Fix", "x_nm": wp.x_nm, "y_nm": wp.y_nm})
            parts.append(f"FIX ({wp.x_nm:.1f},{wp.y_nm:.1f})")
        else:
            toks.append({"kind": "Dogleg", "s": wp.s, "d_nm": wp.d_nm})
            parts.append(f"OFFSET {wp.d_nm:+.1f}nm at {wp.s:.2f}")
    for t in getattr(chain, "tokens", ()):
        name = type(t).__name__
        d = clean(t)
        d["kind"] = name
        toks.append(d)
        ts = f"@{t.t_start:.0f}s"
        if name == "Speed":
            parts.append(f"SPD {t.cas_kt:.0f}kt{ts}")
        elif name == "Vector":
            parts.append(f"VEC {t.delta_hdg_deg:+.0f}°/{t.dist_nm:.1f}nm{ts}")
        elif name == "Arc":
            parts.append(f"ARC R{t.radius_nm:.1f} {t.sweep_deg:+.0f}°{ts}")
        else:
            parts.append(f"{name}{ts}")
    join = getattr(chain, "join", None)
    if join is not None:
        parts.append(f"JOIN {join.s_join_nm:.1f}nm/{join.intercept_deg:.0f}°")
    return {
        "text": " | ".join(parts) if parts else "direct",
        "tokens": toks,
        "n_tokens": len(toks),
        "join": clean(join),
    }


def traj_view(tr: Trajectory4D, max_points: int = MAX_TRAJ_POINTS) -> dict[str, Any]:
    n = tr.n_samples
    if n > max_points:
        idx = np.unique(np.linspace(0, n - 1, max_points).round().astype(int))
    else:
        idx = np.arange(n)
    xyz = tr.xyz[idx]
    return {
        "t": np.round(tr.t_s[idx], 1).tolist(),
        "x": np.round(xyz[:, 0], 3).tolist(),
        "y": np.round(xyz[:, 1], 3).tolist(),
        "z": np.round(xyz[:, 2], 0).tolist(),
        "cas": np.round(tr.cas_kt[idx], 1).tolist(),
    }


def wave_solution_view(
    wave: ArrivalWave,
    sol: Any,
    nominal_faf_s: Mapping[str, float] | None = None,
    *,
    max_traj_points: int = MAX_TRAJ_POINTS,
) -> dict[str, Any]:
    """Per-wave plan preview: status, costs, sequence, per-flight chains and trajectories."""
    fz = sol.feasibility
    flights = []
    for f in wave.flights:
        tr = sol.trajectories.get(f.flight_id)
        ch = sol.chains.get(f.flight_id)
        row: dict[str, Any] = {
            "flight_id": f.flight_id,
            "entry_fix": f.entry_fix,
            "wake": f.wake,
            "aircraft_type": f.aircraft_type,
            "entry_time_s": f.entry_time_s,
            "chain": chain_view(ch),
        }
        t_nom = nominal_faf_s.get(f.flight_id) if nominal_faf_s else None
        row["t_nom_s"] = clean(t_nom)
        row["t_ref_s"] = clean(t_nom)
        if tr is not None:
            row.update(
                faf_time_s=clean(tr.faf_time_s),
                delay_s=clean(max(0.0, tr.faf_time_s - t_nom) if t_nom is not None else None),
                fuel_kg=clean(tr.fuel_kg),
                n_tokens=tr.n_tokens,
                off_chart=bool(tr.off_chart),
                sim_ok=bool(tr.strangetide_feasible and tr.reached_gate),
                status=tr.status_detail,
                traj=traj_view(tr, max_traj_points),
            )
        flights.append(row)
    j_ops = clean(sol.j_ops)
    surrogate = clean(sol.surrogate)
    toll = surrogate - j_ops if (j_ops is not None and surrogate is not None) else None
    reasons = list(fz.reasons)
    return {
        "wave_id": wave.wave_id,
        "kind": wave.kind,
        "feasible": bool(sol.feasible),
        "j_ops": j_ops,
        "surrogate": surrogate,
        "toll": toll,
        "n_sim_calls": int(getattr(sol, "n_sim_calls", 0)),
        "sequence_order": list(sol.sequence_order),
        "reasons": reasons[:MAX_REASONS],
        "n_reasons": len(reasons),
        "counts": {
            "missing": len(fz.missing_flights),
            "sim_failures": len(fz.sim_failures),
            "gate_failures": len(fz.gate_failures),
            "keepout": len(fz.keepout_violations),
            "sep_conflicts": len(fz.separation_conflicts),
            "off_chart": fz.n_off_chart,
        },
        "widening": [clean(e) for e in getattr(sol, "widening_events", ())],
        "flights": flights,
    }


def topology_view(
    trajectories: Iterable[Trajectory4D], grid: Grid3D, max_edges: int = 4000
) -> dict[str, Any]:
    """Ordered 3D cell-transition graph of the given trajectories (what Phase 2 extracts from).

    ``edges`` rows are ``[k1, j1, i1, k2, j2, i2, count]``; ``nodes`` rows ``[k, j, i, visits]``.
    """
    edges: Counter[tuple[int, ...]] = Counter()
    visits: Counter[tuple[int, int, int]] = Counter()
    n_traj = 0
    for tr in trajectories:
        n_traj += 1
        idx = grid.cell_index(tr.xyz[:, 0], tr.xyz[:, 1], tr.xyz[:, 2])
        seq: list[tuple[int, int, int]] = []
        for row in idx:
            if row[0] < 0:
                continue
            c = (int(row[0]), int(row[1]), int(row[2]))
            if not seq or seq[-1] != c:
                seq.append(c)
        for c in set(seq):
            visits[c] += 1
        for a, b in zip(seq, seq[1:], strict=False):
            edges[a + b] += 1
    top = edges.most_common(max_edges)
    return {
        "n_trajectories": n_traj,
        "edges": [list(k) + [v] for k, v in top],
        "nodes": [list(k) + [v] for k, v in visits.items()],
        "n_edges_total": len(edges),
    }


def chart_view(chart: Any) -> dict[str, Any]:
    """``ProcedureChart`` -> branches (nodes incl. RF centers, delay variants), route graph, pruning log."""
    branches = []
    for b in chart.branches:
        branches.append(
            {
                "branch_id": b.branch_id,
                "entry_fix": b.entry_fix,
                "runway": getattr(b, "runway", ""),
                "support_count": b.support_count,
                "wave_ids": list(b.wave_ids),
                "median_delay_s": clean(b.median_delay_s),
                "alt_profile_ft": clean(getattr(b, "alt_profile_ft", None)),
                "transition_support": clean(getattr(b, "transition_support", None)),
                "turn_support": clean(getattr(b, "turn_support", None)),
                "n_legs": b.n_legs,
                "nodes": [clean(n) for n in b.nodes],
                "stretch": [
                    {
                        "ident": v.ident,
                        "kind": v.kind,
                        "extra_nm": clean(v.extra_nm),
                        "nodes": [clean(n) for n in v.nodes],
                    }
                    for v in getattr(b, "stretch", ())
                ],
            }
        )
    return {
        "name": chart.name,
        "branch_count": chart.branch_count,
        "branches": branches,
        "graph": clean(getattr(chart, "graph", None)),
        "validation": clean(getattr(chart, "validation", ())),
        "unassigned": clean(getattr(chart, "unassigned", ())),
        "pruning_log": [clean(p) for p in getattr(chart, "pruning_log", ())],
    }
