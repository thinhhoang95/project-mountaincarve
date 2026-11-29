"""Milestone 0 + Milestone 1 experiment on real KDFW Runway 18R ADS-B arrival waves.

Batch contents (see the generated ``README.md`` for the actual numbers):

* exp01  Milestone 0: unperturbed direct-flight pressure and Stage 1 pre-screen calibration
  (production-equivalent call: real leaders, floor, ``top_k``).
* exp02  Milestone 1 policy comparison on a matched wave bank: free sequencer (operational
  baseline), a matched Phase 1 ablation (``lam_final`` 0 versus the regularized value, all else
  identical), the extracted chart (node and distance turn-in), the polished chart and the
  hand-designed chart. Completion, fallback and off-chart flights are reported apart from
  fuel/delay (plan section 3.2); paired metrics only on mutually complete sets.
* exp03  Robustness, one factor at a time (shifted grid origin only; seed only).
* exp04  Extraction-failure diagnostic (plan section 6 M1).
* exp05  Hand-designed chart finding.

Inputs come only from the curated days of the seasonal demand catalog. Everything that
determines the result is written to ``manifest.json``. Outputs go to
``output/YYYY-MM-DD_HHMM_kdfw_18r_m0_m1[_N]/``.
"""

from __future__ import annotations

import argparse
import dataclasses
import datetime as dt
import hashlib
import json
import math
import re
import subprocess
import time
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pyarrow.parquet as pq

from mountaincarve.adsb.airports import KDFW
from mountaincarve.adsb.waves import (
    build_waves_from_adsb,
    make_kdfw_18r_env,
    select_benchmark_waves,
)
from mountaincarve.chart.extract import ProcedureChart, extract_chart
from mountaincarve.chart.polish import polish_chart
from mountaincarve.chart.sequencer import (
    ChartSequencerConfig,
    build_hand_designed_merge_chart,
    chart_levers_for_flight,
    solve_wave_on_chart,
)
from mountaincarve.chart.validate import branch_polyline
from mountaincarve.env import (
    ArrivalWave,
    FeasibilityReport,
    TmaEnvironment,
    check_faf_gate,
    check_keep_outs,
    check_wave_feasibility,
)
from mountaincarve.inner.candidates import generate_candidates
from mountaincarve.inner.cps import separation_time
from mountaincarve.inner.prescreen import PrescreenCalibration, calibrate_prescreen
from mountaincarve.inner.sequencer import SequencerConfig, WaveSolution, WideningEvent, solve_wave
from mountaincarve.inner.simulator import StrangetideSimulator
from mountaincarve.metrics import PolicyWaveEval, build_policy_eval, summarize_policy
from mountaincarve.outer.phase1 import Phase1Result, run_phase1
from mountaincarve.outer.schedule import Phase1Config

# ----------------------------------------------------------------------------------------
# Fixed experiment settings (decisions recorded in the report and the manifest)
# ----------------------------------------------------------------------------------------
CATALOG_REL = "output/2026-11-29_1053_kdfw_seasonal_demand/README.md"
MAX_WAVES = 5000  # build every window of the curated days; selection happens afterwards
N_NOMINAL = 3
N_BURST = 3
COMPRESS_BURST = 0.75
DEFAULT_ENTRY_CAPTURE_NM = 9.0  # NW entry scatter is up to 8.7 NM (SW up to 5.5 NM) in this data
ENTRY_CAPTURE_NM = DEFAULT_ENTRY_CAPTURE_NM  # overridden by --entry-capture-nm (sensitivity runs)
LARGE_CAPTURE_NM = 15.0  # entry-capture probe of the failure diagnostic
HAND_WIDE_CAPTURE_NM = 12.0  # hand-chart sensitivity in exp05 only


def _hand_alt_capture_nm() -> float:
    """The other capture radius shown in exp05 (wider than the one used, or the default)."""
    if ENTRY_CAPTURE_NM < HAND_WIDE_CAPTURE_NM:
        return HAND_WIDE_CAPTURE_NM
    return DEFAULT_ENTRY_CAPTURE_NM
POLISH_MAX_EVALS = 12
POLISH_STEP_NM = 1.5
ROBUST_SEED = 7
ROBUST_SHIFT_NM = 1.0  # half a cell on the 2 NM grid, in x and y


def _seq_config(seed: int = 0) -> SequencerConfig:
    """The ONE inner sequencer setting: free baseline, Phase 1 (both lam) and robustness runs."""
    return SequencerConfig(
        beam_width=3, cps=2, n_candidates=36, top_k=6, eta_tol_s=35.0, run_1opt=True, seed=seed
    )


def _chart_config(mode: str = "turn_in_node") -> ChartSequencerConfig:
    """The ONE chart sequencer setting: pruning, polish, all chart replays, hand chart."""
    return ChartSequencerConfig(
        turn_in_mode=mode,  # type: ignore[arg-type]
        beam_width=3,
        cps=2,
        entry_capture_nm=ENTRY_CAPTURE_NM,
    )


P1_CONFIG = Phase1Config(explore_iters=4, mm_iters=5, lam_final=12.0, min_batch_size=4)
LAM_FINAL_ABLATION = 0.0
EXTRACT_KW: dict[str, Any] = {"name": "phase2_extracted"}  # defaults otherwise, see manifest


# ----------------------------------------------------------------------------------------
# Small formatting helpers
# ----------------------------------------------------------------------------------------
def fmt(val: float | int | None, spec: str = ".1f") -> str:
    """Format a number; None, NaN and +-inf print as ``n/a``."""
    if val is None:
        return "n/a"
    if isinstance(val, float) and not math.isfinite(val):
        return "n/a"
    return format(val, spec)


def short_id(wave_id: str) -> str:
    """``burst_01_KDFW_18R_w134_burst`` -> ``burst_01/w134``."""
    m = re.match(r"^(burst|nominal)_(\d+)_KDFW_18R_(w\d+)_", wave_id)
    return f"{m.group(1)}_{m.group(2)}/{m.group(3)}" if m else wave_id


def esc(text: object) -> str:
    return str(text).replace("|", "\\|").replace("\n", " ")


def md_table(headers: Sequence[str], rows: Sequence[Sequence[object]]) -> list[str]:
    out = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join(":---" if i == 0 else ":---:" for i in range(len(headers))) + " |",
    ]
    out += ["| " + " | ".join(esc(c) for c in r) + " |" for r in rows]
    return out


def jsonable(obj: Any) -> Any:
    """Recursively convert dataclasses, numpy, tuple keys and non-finite floats for JSON."""
    if dataclasses.is_dataclass(obj) and not isinstance(obj, type):
        return {f.name: jsonable(getattr(obj, f.name)) for f in dataclasses.fields(obj)}
    if isinstance(obj, dict):
        return {
            (">".join(map(str, k)) if isinstance(k, tuple) else str(k)): jsonable(v)
            for k, v in obj.items()
        }
    if isinstance(obj, (list, tuple, set, frozenset)):
        return [jsonable(v) for v in obj]
    if isinstance(obj, np.ndarray):
        return jsonable(obj.tolist())
    if isinstance(obj, np.generic):
        return jsonable(obj.item())
    if isinstance(obj, float):
        return obj if math.isfinite(obj) else None
    if isinstance(obj, Path):
        return str(obj)
    return obj


def _git(args: list[str], cwd: Path) -> str:
    try:
        res = subprocess.run(
            ["git", *args], cwd=cwd, capture_output=True, text=True, timeout=60, check=False
        )
        return res.stdout.strip() if res.returncode == 0 else f"unavailable: {res.stderr.strip()}"
    except (OSError, subprocess.SubprocessError) as exc:
        return f"unavailable: {exc}"


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def new_out_dir(repo: Path, stamp: str) -> Path:
    suffix = (
        "" if ENTRY_CAPTURE_NM == DEFAULT_ENTRY_CAPTURE_NM else f"_cap{ENTRY_CAPTURE_NM:g}"
    )
    base = repo / "output" / f"{stamp}_kdfw_18r_m0_m1{suffix}"
    out = base
    n = 2
    while out.exists():
        out = base.with_name(f"{base.name}_{n}")
        n += 1
    out.mkdir(parents=True)
    return out


# ----------------------------------------------------------------------------------------
# Inputs: curated days only (Codex M11)
# ----------------------------------------------------------------------------------------
def curated_days(catalog: Path) -> list[str]:
    """Local days listed in the seasonal catalog table (``| YYYY-MM-DD Wed | ...``)."""
    days = re.findall(r"^\| (\d{4}-\d{2}-\d{2}) \w{3} \|", catalog.read_text("utf-8"), re.M)
    if not days:
        raise ValueError(f"no curated days found in {catalog}")
    return days


def curated_demand_files(demand_dir: Path, catalog: Path) -> tuple[list[Path], list[Path]]:
    """Return (curated files, other parquet files present but excluded).

    A local America/Chicago day spans two UTC files (day ``D`` and ``D+1``).
    """
    names: set[str] = set()
    for d in curated_days(catalog):
        d0 = dt.date.fromisoformat(d)
        names |= {d0.isoformat(), (d0 + dt.timedelta(days=1)).isoformat()}
    present = {p.stem: p for p in demand_dir.glob("*.parquet")}
    used = [present[n] for n in sorted(names) if n in present]
    excluded = [p for n, p in sorted(present.items()) if n not in names]
    return used, excluded


def load_demand_files(files: Sequence[Path]) -> pd.DataFrame:
    frames = [pq.read_table(f).to_pandas() for f in files]
    df = pd.concat(frames, ignore_index=True)
    df = df.drop_duplicates(subset="flight_id", keep="first")
    return df.sort_values("entry_time", kind="stable").reset_index(drop=True)


def select_waves(all_waves: list[ArrivalWave]) -> tuple[list[ArrivalWave], dict[str, Any]]:
    """Choose the bank: both streams in every wave; truthful kind labels.

    Bursts: the densest natural windows, entry times compressed by ``COMPRESS_BURST``.
    Nominal: evenly spread over the gap-sorted pool of NATURALLY nominal windows only, so a
    wave labelled nominal never comes from a natural burst window.
    """
    both = [w for w in all_waves if {f.entry_fix for f in w.flights} == {"NW", "SW"}]
    bursts = select_benchmark_waves(
        both, n_nominal=0, n_burst=N_BURST, compress_burst_factor=COMPRESS_BURST
    )
    nominal_pool = [w for w in both if w.kind == "nominal"]
    nominals = select_benchmark_waves(nominal_pool, n_nominal=N_NOMINAL, n_burst=0)
    by_id = {w.wave_id: w for w in all_waves}
    info: dict[str, Any] = {
        "n_windows_total": len(all_waves),
        "n_windows_both_streams": len(both),
        "n_natural_nominal_pool": len(nominal_pool),
        "waves": {},
    }
    bench = [*bursts, *nominals]
    for w in bench:
        orig_id = re.sub(r"^(burst|nominal)_\d+_", "", w.wave_id)
        orig = by_id.get(orig_id)
        info["waves"][w.wave_id] = {
            "orig_wave_id": orig_id,
            "orig_kind": orig.kind if orig else None,
            "natural_mean_gap_s": orig.source_meta.get("mean_gap_s") if orig else None,
            "label_ok": (
                (w.kind == "burst" and w.wave_id.startswith("burst_"))
                or (w.kind == "nominal" and w.wave_id.endswith("_nominal"))
            )
            and orig is not None
            and orig.kind == w.kind,
        }
    return bench, info


def wave_label_text(w: ArrivalWave, info: dict[str, Any]) -> str:
    rec = info["waves"][w.wave_id]
    comp = w.source_meta.get("compressed_by")
    return f"compressed x{comp}" if comp else "natural timing" + ("" if rec["label_ok"] else " (!)")


def wave_manifest(w: ArrivalWave, info: dict[str, Any]) -> dict[str, Any]:
    streams = Counter(f.entry_fix for f in w.flights)
    t0 = w.source_meta.get("t0_unix")
    return {
        "wave_id": w.wave_id,
        "kind": w.kind,
        "streams": dict(streams),
        "mean_gap_s": w.source_meta.get("mean_gap_s"),
        "t0_utc": (
            dt.datetime.fromtimestamp(int(t0), dt.UTC).isoformat() if t0 is not None else None
        ),
        "source_meta": w.source_meta,
        "selection": info["waves"][w.wave_id],
        "flights": [
            {
                "flight_id": f.flight_id,
                "stream": f.entry_fix,
                "entry_time_s": f.entry_time_s,
                "entry_x_nm": round(f.entry_x_nm, 3),
                "entry_y_nm": round(f.entry_y_nm, 3),
                "entry_alt_ft": f.entry_alt_ft,
                "entry_cas_kt": round(f.entry_cas_kt, 2),
                "wake": f.wake,
            }
            for f in w.flights
        ],
    }


def env_manifest(env: TmaEnvironment) -> dict[str, Any]:
    return {
        "name": env.name,
        "grid": env.grid,
        "faf_gate": env.faf_gate,
        "keep_outs": env.keep_outs,
        "cost_weights": env.cost_weights,
        "vertical_sep_ft": env.vertical_sep_ft,
        "wake_time_sep_s": dict(env.wake_time_sep_s),
        "wake_horiz_sep_nm": dict(env.wake_horiz_sep_nm),
    }


# ----------------------------------------------------------------------------------------
# Policy records
# ----------------------------------------------------------------------------------------
@dataclass
class PolicyRun:
    """Normalized outcome of one policy on the bank (chart-only for chart policies)."""

    name: str
    evals: list[PolicyWaveEval]
    reasons: dict[str, str]
    branch_count: int | None = None
    is_chart: bool = False
    # chart policies: wave_id -> (fallback feasible, n_off_chart flights, fallback consistent)
    audit: dict[str, tuple[bool, int, bool]] = field(default_factory=dict)
    levers: dict[str, dict[str, dict[str, Any]]] = field(default_factory=dict)
    seconds: float = 0.0

    def complete_ids(self) -> set[str]:
        return {e.wave_id for e in self.evals if e.complete_primary}

    def eval_of(self, wave_id: str) -> PolicyWaveEval:
        return next(e for e in self.evals if e.wave_id == wave_id)


def first_reason(
    rep: FeasibilityReport, widening: Sequence[WideningEvent] = (), ok: bool = False
) -> str:
    """First failure reason (``-`` if complete), enriched by terminal widening events."""
    if ok:
        return "-"
    base = rep.reasons[0] if rep.reasons else "no reason recorded"
    fails = [e for e in widening if e.tier == 3 and not e.recovered]
    if fails:
        return f"{base}; {fails[0].flight_id}: {fails[0].reason}"
    if widening or base.startswith("missing"):
        return f"{base}; no terminal widening event logged (beam emptied by CPS/separation)"
    return base


def solution_run(
    name: str,
    bench: Sequence[ArrivalWave],
    sols: dict[str, WaveSolution],
    sim: StrangetideSimulator,
    seconds: float,
) -> PolicyRun:
    evals, reasons = [], {}
    for w in bench:
        s = sols[w.wave_id]
        evals.append(
            build_policy_eval(
                w,
                s.trajectories,
                sim,
                complete_primary=s.feasible,
                feasible_with_fallback=s.feasible,
                n_off_chart=0,
                j_ops=s.j_ops,
            )
        )
        reasons[w.wave_id] = first_reason(s.feasibility, s.widening_events, ok=s.feasible)
    return PolicyRun(name, evals, reasons, seconds=seconds)


def chart_run(
    name: str,
    chart: ProcedureChart,
    bench: Sequence[ArrivalWave],
    env: TmaEnvironment,
    sim: StrangetideSimulator,
    cfg: ChartSequencerConfig,
) -> PolicyRun:
    """Chart-only replay (no fallback) plus a separate off-chart fallback audit replay."""
    t0 = time.perf_counter()
    assert not cfg.allow_off_chart_fallback
    audit_cfg = replace(cfg, allow_off_chart_fallback=True)
    evals, reasons, audit, levers = [], {}, {}, {}
    for w in bench:
        s = solve_wave_on_chart(w, chart, env, sim, config=cfg)
        evals.append(
            build_policy_eval(
                w,
                s.trajectories,
                sim,
                complete_primary=s.chart_only_feasible,
                feasible_with_fallback=s.chart_only_feasible,
                n_off_chart=0,
                j_ops=s.j_ops,
            )
        )
        reasons[w.wave_id] = first_reason(s.feasibility, ok=s.chart_only_feasible)
        if s.chart_only_feasible:
            levers[w.wave_id] = {
                fid: dataclasses.asdict(lv) for fid, lv in s.assigned_levers.items()
            }
            if any(tr.off_chart for tr in s.trajectories.values()):
                raise AssertionError(f"{name}/{w.wave_id}: off-chart trajectory in chart-only run")
        fb = solve_wave_on_chart(w, chart, env, sim, config=audit_cfg)
        audit[w.wave_id] = (
            bool(fb.feasible_with_fallback),
            int(fb.n_off_chart_interventions),
            fb.chart_only_feasible == s.chart_only_feasible,
        )
    return PolicyRun(
        name,
        evals,
        reasons,
        branch_count=chart.branch_count,
        is_chart=True,
        audit=audit,
        levers=levers,
        seconds=time.perf_counter() - t0,
    )


def chart_only_complete_ids(
    chart: ProcedureChart,
    bench: Sequence[ArrivalWave],
    env: TmaEnvironment,
    sim: StrangetideSimulator,
    cfg: ChartSequencerConfig,
) -> dict[str, bool]:
    return {
        w.wave_id: bool(solve_wave_on_chart(w, chart, env, sim, config=cfg).chart_only_feasible)
        for w in bench
    }


# ----------------------------------------------------------------------------------------
# Paired comparison tables
# ----------------------------------------------------------------------------------------
def composition(ids: Sequence[str], kinds: dict[str, str]) -> str:
    c = Counter(kinds[i] for i in ids)
    return f"{c.get('nominal', 0)} nominal, {c.get('burst', 0)} burst"


def scored_rows(
    runs: Sequence[PolicyRun], ids: set[str], env: TmaEnvironment, kinds: dict[str, str]
) -> list[list[object]]:
    rows: list[list[object]] = []
    for r in runs:
        s = summarize_policy(
            r.name, r.evals, env, branch_count=r.branch_count, paired_wave_ids=set(ids)
        )
        jm = float(np.mean([e.j_ops for e in r.evals if e.wave_id in ids])) if ids else math.nan
        rows.append(
            [
                r.name,
                s.n_scored,
                sum(1 for i in ids if kinds[i] == "burst"),
                fmt(s.mean_fuel_kg),
                fmt(s.mean_fuel_per_flight_kg),
                fmt(s.mean_delay_s),
                fmt(s.p90_delay_s),
                fmt(s.p95_delay_s),
                fmt(s.max_delay_s),
                fmt(jm),
                s.upstream_occupied_cells,
                fmt(s.upstream_effective_cells),
            ]
        )
    return rows


SCORED_HEADERS = [
    "Policy",
    "n scored",
    "of which burst",
    "Fuel kg / wave (total)",
    "Fuel kg / flight",
    "Mean delay (s)",
    "p90 (s)",
    "p95 (s)",
    "Max (s)",
    "Mean J_ops",
    "Upstream cells",
    "Eff. cells (1/HHI)",
]


def paired_block(
    ref: PolicyRun, other: PolicyRun, env: TmaEnvironment, kinds: dict[str, str]
) -> tuple[list[str], dict[str, Any]]:
    ids = sorted(ref.complete_ids() & other.complete_ids())
    title = f"### {other.name} vs {ref.name} (mutual set of these two policies)"
    lines = [title, ""]
    if not ids:
        lines += ["No wave is complete under both policies; nothing to pair.", ""]
    else:
        lines += [
            f"n_scored = {len(ids)} ({composition(ids, kinds)}): "
            + ", ".join(f"`{i}`" for i in ids),
            "",
            *md_table(SCORED_HEADERS, scored_rows([ref, other], set(ids), env, kinds)),
            "",
        ]
    return lines, {"ids": ids, "composition": composition(ids, kinds) if ids else "none"}


# ----------------------------------------------------------------------------------------
# Experiment 1: M0
# ----------------------------------------------------------------------------------------
def pick_calibration_cases(
    wave: ArrivalWave,
    sol: WaveSolution,
    env: TmaEnvironment,
    sim: StrangetideSimulator,
) -> list[dict[str, Any]]:
    """Two NW and two SW flights with the most separation contention (slot - nominal)."""
    noms = sim.get_wave_nominals(wave)
    by_id = {f.flight_id: f for f in wave.flights}
    order = sorted(sol.trajectories, key=lambda i: (sol.trajectories[i].faf_time_s, i))
    cases: list[dict[str, Any]] = []
    for pos, fid in enumerate(order):
        f = by_id[fid]
        leaders = [by_id[p] for p in order[:pos]]
        t_sep = separation_time(
            (sol.trajectories[p.flight_id].faf_time_s, env.time_sep(p.wake, f.wake))
            for p in leaders
        )
        slot = max(noms[fid].t_nom_s, t_sep) if math.isfinite(t_sep) else noms[fid].t_nom_s
        cases.append(
            {
                "flight": f,
                "t_sep": t_sep if math.isfinite(t_sep) else None,
                "slot": slot,
                "contention": slot - noms[fid].t_nom_s,
                "leaders": [(sol.trajectories[p.flight_id], p.wake) for p in leaders],
                "n_leaders": len(leaders),
            }
        )
    picked: list[dict[str, Any]] = []
    for stream in ("NW", "SW"):
        pool = [c for c in cases if c["flight"].entry_fix == stream and c["n_leaders"] > 0]
        pool.sort(key=lambda c: -c["contention"])
        picked += pool[:2]
    return picked


def m0_report(
    bench: Sequence[ArrivalWave],
    info: dict[str, Any],
    env: TmaEnvironment,
    sim: StrangetideSimulator,
    free_sols: dict[str, WaveSolution],
    seq_cfg: SequencerConfig,
    out_dir: Path,
    files: Sequence[Path],
    days: Sequence[str],
) -> dict[str, Any]:
    lines = [
        "# Experiment 1: Milestone 0 - KDFW 18R direct-flight pressure and pre-screen calibration",
        "",
        "## Wave bank (inputs and selection)",
        "",
        f"- Curated days (seasonal catalog): {', '.join(days)}. {len(files)} UTC files "
        "(each local day spans two). `2025-11-12` and `2025-11-13` are excluded "
        "(FAA flight reductions, see the catalog); the manifest lists every file with sha256.",
        f"- Windows built from the curated days: {info['n_windows_total']} "
        f"({info['n_windows_both_streams']} contain both NW and SW flights; "
        f"{info['n_natural_nominal_pool']} of those are naturally nominal).",
        "- Windows are 900 s / at most 7 flights; entry points are projected radially onto a "
        "38 NM circle (see `adsb/waves.py`), so geometry is real in bearing but not in range.",
        f"- **Bursts are synthetic in timing.** The {N_BURST} burst waves are the densest "
        f"natural windows with entry times multiplied by {COMPRESS_BURST} "
        "(time-compression, `select_benchmark_waves`). They are stress cases, not observed "
        "traffic. Their natural mean gaps are in the table.",
        f"- Nominal waves: {N_NOMINAL} windows spread over the gap-sorted pool of NATURALLY "
        "nominal windows only (a wave labelled nominal is never a natural burst window). "
        "Every wave contains both NW and SW flights.",
        "",
    ]
    rows = []
    for w in bench:
        rec = info["waves"][w.wave_id]
        streams = Counter(f.entry_fix for f in w.flights)
        rows.append(
            [
                f"`{w.wave_id}`",
                w.kind,
                wave_label_text(w, info),
                len(w.flights),
                f"{streams['NW']}/{streams['SW']}",
                fmt(rec["natural_mean_gap_s"]),
                fmt(w.source_meta.get("mean_gap_s")),
                "yes" if rec["label_ok"] else "NO",
            ]
        )
    lines += md_table(
        [
            "Wave",
            "Kind",
            "Timing",
            "Flights",
            "NW/SW",
            "Natural gap (s)",
            "Used gap (s)",
            "Label ok",
        ],
        rows,
    )
    lines += [
        "",
        "## Unperturbed direct-flight feasibility",
        "",
        "FAF-spacing violations (time spacing at the FAF below the wake minimum) and 4D "
        "separation conflicts (horizontal/vertical, upstream) are separate columns.",
        "",
    ]
    rows = []
    for w in bench:
        noms = sim.get_wave_nominals(w)
        rep = check_wave_feasibility(w, {fid: i.nominal_traj for fid, i in noms.items()}, env)
        rows.append(
            [
                f"`{w.wave_id}`",
                w.kind,
                rep.feasible,
                len(rep.sim_failures),
                len(rep.gate_failures),
                len(rep.keepout_violations),
                len(rep.faf_spacing_violations),
                len(rep.separation_conflicts),
            ]
        )
    lines += md_table(
        [
            "Wave",
            "Kind",
            "Feasible",
            "Sim fail",
            "Gate fail",
            "Keep-out",
            "FAF-spacing viol.",
            "4D sep. conflicts",
        ],
        rows,
    )

    # ---- calibration -------------------------------------------------------------------
    cal_wave = next(
        (
            w
            for w in bench
            if free_sols[w.wave_id].feasible
            and len(pick_calibration_cases(w, free_sols[w.wave_id], env, sim)) == 4
        ),
        None,
    )
    cal_json: list[dict[str, Any]] = []
    lines += [
        "",
        "## Stage 1 pre-screen calibration (full Strangetide verification of every candidate)",
        "",
    ]
    if cal_wave is None:
        lines += ["No wave with a feasible free solution and 2 NW + 2 SW contended flights."]
    else:
        sol = free_sols[cal_wave.wave_id]
        cases = pick_calibration_cases(cal_wave, sol, env, sim)
        noms = sim.get_wave_nominals(cal_wave)
        lines += [
            f"Wave `{cal_wave.wave_id}` ({cal_wave.kind}), leaders and slots taken from the free "
            f"solution. Flights: the two NW and the two SW with the largest separation "
            f"contention (slot minus nominal FAF time). Production settings: eta_tol "
            f"{seq_cfg.eta_tol_s:.0f} s, top_k {seq_cfg.top_k}, {seq_cfg.n_candidates} "
            "candidates, hard floor = latest leader + wake spacing (the value the sequencer "
            "passes as `t_floor_s`). 'no leaders' repeats the same slot with an empty "
            "scheduled set (no floor), as in the old harness.",
            "",
        ]
        rows = []
        pooled = {"true": 0, "surv": 0, "topk": 0, "calls": 0}
        for c in cases:
            f = c["flight"]
            t_nom = noms[f.flight_id].t_nom_s
            cands = generate_candidates(
                f,
                max(0.0, c["slot"] - t_nom),
                rng=np.random.default_rng(0),
                n_candidates=seq_cfg.n_candidates,
                expanded=False,
            )
            for case_name, sched, floor in (
                ("leaders+floor", c["leaders"], c["t_sep"]),
                ("no leaders", [], None),
            ):
                cal = calibrate_prescreen(
                    f,
                    cands,
                    noms[f.flight_id],
                    c["slot"],
                    sched,
                    cal_wave.wind,
                    env,
                    sim,
                    eta_tol_s=seq_cfg.eta_tol_s,
                    top_k=seq_cfg.top_k,
                    t_floor_s=floor,
                )
                rows.append(_cal_row(f, case_name, c, t_nom, cal))
                cal_json.append(
                    {
                        "flight_id": f.flight_id,
                        "stream": f.entry_fix,
                        "case": case_name,
                        "slot_minus_nominal_s": c["contention"],
                        "result": cal,
                    }
                )
                if case_name == "leaders+floor":
                    pooled["true"] += cal.n_true_feasible
                    pooled["surv"] += cal.n_feasible_in_prescreen
                    pooled["topk"] += cal.n_feasible_in_topk
                    pooled["calls"] += 1
        lines += md_table(
            [
                "Flight",
                "Stream",
                "Case",
                "Slot-nom (s)",
                "Floor-nom (s)",
                "Cands",
                "Stage-1 pass",
                "True feasible",
                "Feas. in Stage-1",
                "Feas. in top-K",
                "False-rej. rate",
                "False rej. by reason",
                "Best feas. survives",
                "Best feas. in top-K",
                "Signed ETA err (s)",
                "Abs. ETA err (s)",
            ],
            rows,
        )
        frr = (pooled["true"] - pooled["surv"]) / pooled["true"] if pooled["true"] else math.nan
        lines += [
            "",
            f"Pooled over the {pooled['calls']} production-equivalent (leaders+floor) cases: "
            f"{pooled['true']} truly feasible candidates, {pooled['surv']} survive Stage 1, "
            f"{pooled['topk']} are inside the top-{seq_cfg.top_k}; false-rejection rate "
            f"{fmt(frr, '.2f')}. Signed ETA error is estimate minus simulated FAF time; "
            "'best feas.' is the truly feasible candidate with the lowest real cost. Four "
            "flights from one wave: a small sample, not a certification of the filter.",
        ]
    (out_dir / "exp01_m0_calibration.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return {"calibration_wave": cal_wave.wave_id if cal_wave else None, "cases": cal_json}


def _cal_row(
    f: Any, case_name: str, c: dict[str, Any], t_nom: float, cal: PrescreenCalibration
) -> list[object]:
    reasons = ", ".join(f"{k}:{v}" for k, v in sorted(cal.false_rejections_by_reason.items()))
    return [
        f"`{f.flight_id}`",
        f.entry_fix,
        case_name,
        fmt(c["contention"]),
        fmt(None if math.isnan(cal.floor_s) else cal.floor_s - t_nom),
        cal.n_total,
        cal.n_prescreen_passed,
        cal.n_true_feasible,
        cal.n_feasible_in_prescreen,
        cal.n_feasible_in_topk,
        fmt(cal.false_rejection_rate, ".2f"),
        reasons or "-",
        "n/a" if cal.best_feasible_survived is None else cal.best_feasible_survived,
        "n/a" if cal.best_feasible_in_topk is None else cal.best_feasible_in_topk,
        fmt(cal.mean_eta_signed_err_s),
        fmt(cal.mean_eta_abs_err_s),
    ]


# ----------------------------------------------------------------------------------------
# Phase 1 and chart reporting helpers
# ----------------------------------------------------------------------------------------
def mono_text(p1: Phase1Result) -> str:
    objs = list(p1.mm_objectives)
    recomputed = (
        None if len(objs) < 2 else all(b <= a + 1e-6 for a, b in zip(objs, objs[1:], strict=False))
    )
    if p1.mm_objective_monotone is None:
        flag = "no comparison made (fewer than two objective values)"
    else:
        flag = str(p1.mm_objective_monotone)
    rec = "n/a" if recomputed is None else str(recomputed)
    return f"{flag}; recomputed from unrounded trace: {rec}"


def p1_summary_lines(label: str, p1: Phase1Result, seconds: float) -> list[str]:
    objs = ", ".join(f"{x:.4f}" for x in p1.mm_objectives)
    n_mm_updates = sum(h.n_accepted_updates for h in p1.history if h.stage == "mm")
    lines = [
        f"### {label}",
        "",
        f"- lam_final = {p1.final_params.lam:g}; wall {seconds:.1f} s.",
        f"- **MM status: `{p1.mm_status}`.** MM cohort: {len(p1.mm_wave_ids)}/{len(p1.waves)} "
        "waves; the final-stage objective and the chart see ONLY this cohort.",
        "- Excluded waves (no feasible solution after retries): "
        + (", ".join(f"`{i}`" for i in p1.excluded_wave_ids) or "none"),
        f"- MM objective monotone: {mono_text(p1)}.",
        f"- MM updates accepted over all MM iterations: {n_mm_updates}"
        + (" (descent held vacuously: nothing moved)." if n_mm_updates == 0 else "."),
        f"- MM objective trace (first, last of {len(p1.mm_objectives)}): "
        + (f"{p1.mm_objectives[0]:.4f} -> {p1.mm_objectives[-1]:.4f}" if objs else "n/a")
        + " (full unrounded trace in summary.json).",
        "",
    ]
    rows = [
        [
            h.iteration,
            h.stage,
            h.n_waves_eval,
            h.n_feasible,
            h.n_infeasible,
            h.n_accepted_updates,
            fmt(h.mean_j_ops),
            fmt(h.penalty),
            fmt(h.penalty_excess),
            fmt(h.total_objective),
            f"{h.rel_rho_change:.4f}",
            h.motif_count,
            h.n_excluded,
            h.n_failed_retained,
        ]
        for h in p1.history
    ]
    lines += md_table(
        [
            "Iter",
            "Stage",
            "Eval",
            "Feas",
            "Infeas",
            "Updates",
            "Mean J_ops",
            "Penalty",
            "Penalty excess",
            "Total obj.",
            "Rel dRho",
            "Motifs",
            "Excluded",
            "Failed/retained",
        ],
        rows,
    )
    lines += [
        "",
        "`Penalty excess` is the penalty minus the empty-grid constant and is the number "
        "comparable with J_ops; the raw penalty is dominated by that constant.",
        "",
    ]
    return lines


def chart_lines(chart: ProcedureChart, title: str) -> list[str]:
    lines = [f"### {title}", ""]
    rows = []
    for b in chart.branches:
        rows.append(
            [
                f"`{b.branch_id}`",
                b.entry_fix,
                b.support_count,
                fmt(b.transition_support, ".2f"),
                fmt(b.turn_support, ".2f"),
                fmt(b.max_dev_nm),
                len(b.nodes),
                ", ".join(w.rsplit("_", 1)[0][-12:] for w in b.wave_ids[:3])
                + (" ..." if len(b.wave_ids) > 3 else ""),
            ]
        )
    lines += (
        md_table(
            [
                "Branch",
                "Stream",
                "Support (flights)",
                "Transition support",
                "Turn support",
                "Max dev. (NM)",
                "Nodes",
                "Source waves",
            ],
            rows,
        )
        if rows
        else ["No branches."]
    )
    lines += ["", f"Geometry/fit validation ({len(chart.validation)} entries):"]
    lines += [f"- {v}" for v in chart.validation] or ["- none"]
    lines += [
        "",
        "Unassigned flights (cluster beyond the branch cap): "
        + (
            ", ".join(f"`{u.flight_id}` ({u.entry_fix}, {u.wave_id})" for u in chart.unassigned)
            or "none"
        ),
        "",
    ]
    return lines


def pruning_lines(chart: ProcedureChart) -> list[str]:
    lines = ["### Replay-gated pruning log", ""]
    if not chart.pruning_log:
        return [*lines, "No pruning decisions (no rare branch with a sibling).", ""]
    for pd_ in chart.pruning_log:
        worst = (
            "n/a" if pd_.worst_degradation_frac is None else f"{pd_.worst_degradation_frac:+.1%}"
        )
        lines.append(
            f"- `{pd_.branch_id}` ({pd_.entry_fix}, support={pd_.support_count}): "
            f"pruned={pd_.pruned}; worst per-wave cost change {worst}; {pd_.reason}"
        )
        for r in pd_.replays:
            lines.append(
                f"    - replay `{r.wave_id}`: baseline_ok={r.baseline_ok} "
                f"(J_ops {fmt(r.baseline_cost)}), reduced_ok={r.reduced_ok} "
                f"(J_ops {fmt(r.reduced_cost)})"
            )
    return [*lines, ""]


def branch_json(chart: ProcedureChart) -> list[dict[str, Any]]:
    return [
        {
            "branch_id": b.branch_id,
            "stream": b.entry_fix,
            "support": b.support_count,
            "transition_support": b.transition_support,
            "turn_support": b.turn_support,
            "max_dev_nm": b.max_dev_nm,
            "wave_ids": list(b.wave_ids),
            "alt_profile_ft": list(b.alt_profile_ft) if b.alt_profile_ft else None,
            "nodes": [dataclasses.asdict(n) for n in b.nodes],
        }
        for b in chart.branches
    ]


# ----------------------------------------------------------------------------------------
# Hand-chart finding (exp05)
# ----------------------------------------------------------------------------------------
def _compass(dx_south: float, dy_east: float) -> float:
    return math.degrees(math.atan2(dy_east, -dx_south)) % 360.0


def _turn(h0: float, h1: float) -> float:
    return (h1 - h0 + 180.0) % 360.0 - 180.0


def _violation_of(
    sim: StrangetideSimulator, flight: Any, nodes: Any, cas: float, wind: Any
) -> tuple[str, float]:
    """Strangetide's own first hard violation for a failed lever: (label, margin)."""
    try:
        job = sim._build_job(flight, nodes, cas, wind)  # noqa: SLF001
        if job is None:
            return "compile_plan failed", math.nan
        res = sim._st.simulate_many([job])[0]  # noqa: SLF001
        v = [m for m in res.violations if getattr(m, "hard", False)]
        if not v:
            return "no hard violation recorded", math.nan
        m = v[0]
        return f"{m.id} leg {m.leg_index} [{m.unit}]", float(m.margin)
    except Exception as exc:  # noqa: BLE001
        return f"probe unavailable ({type(exc).__name__})", math.nan


def hand_chart_report(
    hand: ProcedureChart,
    bench: Sequence[ArrivalWave],
    env: TmaEnvironment,
    sim: StrangetideSimulator,
    cfg: ChartSequencerConfig,
    out_dir: Path,
) -> dict[str, Any]:
    stats: dict[tuple[str, str], Counter[str]] = {}
    viol: dict[tuple[str, str], Counter[str]] = {}
    margins: dict[tuple[str, str, str], list[float]] = {}
    for w in bench:
        for f in w.flights:
            lv = chart_levers_for_flight(f, hand.branches_for(f.entry_fix), cfg)
            specs = [(f, nodes, l_.cas_kt, w.wind, 0, False) for l_, nodes in lv]
            for (l_, nodes), tr in zip(lv, sim.simulate_nodes_batch(specs), strict=True):
                key = (f.entry_fix, l_.branch_id)
                st = stats.setdefault(key, Counter())
                st["levers"] += 1
                if not (tr.strangetide_feasible and tr.reached_gate):
                    st["sim_infeasible"] += 1
                    why, margin = _violation_of(sim, f, nodes, l_.cas_kt, w.wind)
                    viol.setdefault(key, Counter())[why] += 1
                    margins.setdefault((*key, why), []).append(margin)
                    continue
                errs = check_faf_gate(tr, env.faf_gate)
                errs += [f"keep-out {k}" for k in check_keep_outs(tr, env.keep_outs)]
                st["gate_or_keepout_fail" if errs else "ok"] += 1
    rows = [
        [
            f"`{b}`",
            s,
            c["levers"],
            c["sim_infeasible"],
            c["gate_or_keepout_fail"],
            c["ok"],
            "; ".join(
                f"{k} x{n} (margin {fmt(min(margins[(s, b, k)]), '.2f')} to "
                f"{fmt(max(margins[(s, b, k)]), '.2f')})"
                for k, n in viol.get((s, b), Counter()).most_common(3)
            )
            or "-",
        ]
        for (s, b), c in sorted(stats.items())
    ]
    lines = [
        "# Experiment 5: Hand-designed chart finding",
        "",
        f"Levers = every (branch route x CAS) option that `chart_levers_for_flight` offers for "
        f"every flight of the {len(bench)}-wave bank (entry_capture_nm={cfg.entry_capture_nm:g}), "
        "simulated individually in Strangetide.",
        "",
        *md_table(
            [
                "Branch",
                "Stream",
                "Levers",
                "Sim infeasible",
                "Gate/keep-out fail",
                "OK",
                "Strangetide hard violation (most common)",
            ],
            rows,
        ),
        "",
        "## Geometry of the hand branches (compass track changes)",
        "",
    ]
    geo_rows = []
    sample: dict[str, Any] = {}
    for w in bench:
        for f in w.flights:
            sample.setdefault(f.entry_fix, f)
    for b in hand.branches:
        f = sample.get(b.entry_fix)
        pts = [(n.x_nm, n.y_nm) for n in b.nodes]
        turns = []
        for i in range(1, len(pts) - 1):
            h0 = _compass(pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1])
            h1 = _compass(pts[i + 1][0] - pts[i][0], pts[i + 1][1] - pts[i][1])
            turns.append(f"{b.nodes[i].ident}:{_turn(h0, h1):+.0f}")
        init = "n/a"
        if f is not None:
            h_leg = _compass(pts[1][0] - f.entry_x_nm, pts[1][1] - f.entry_y_nm)
            init = f"{_turn(sim.entry_heading_deg(f), h_leg):+.0f}"
        geo_rows.append([f"`{b.branch_id}`", init, ", ".join(turns)])
    lines += md_table(
        [
            "Branch",
            "Turn needed at entry to the first leg (deg)",
            "Track change at interior nodes (deg)",
        ],
        geo_rows,
    )
    bad = [b for (s, b), c in stats.items() if c["levers"] and c["sim_infeasible"] == c["levers"]]
    wide = replace(cfg, entry_capture_nm=_hand_alt_capture_nm())
    wide_ok = chart_only_complete_ids(hand, bench, env, sim, wide)
    narrow_ok = chart_only_complete_ids(hand, bench, env, sim, cfg)
    lines += [
        "",
        "## Entry-capture sensitivity of the hand chart (not part of the comparison)",
        "",
        "The hand chart's IF sits at the median entry of the whole bank, so individual flights "
        "can be farther from it than from an extracted branch's IF.",
        "",
        *md_table(
            [
                "Wave",
                f"Chart-only complete, capture {cfg.entry_capture_nm:g} NM (used)",
                f"Chart-only complete, capture {_hand_alt_capture_nm():g} NM",
            ],
            [[f"`{w.wave_id}`", narrow_ok[w.wave_id], wide_ok[w.wave_id]] for w in bench],
        ),
    ]
    lines += [
        "",
        "## Finding",
        "",
        "Branches whose every lever is Strangetide-infeasible: "
        + (", ".join(f"`{b}`" for b in sorted(bad)) or "none")
        + ".",
        "",
    ]
    if bad:
        lines += [
            "A branch with no flyable lever is unusable as charted (see the violation and turn "
            "columns above). The hand baseline is then weaker than intended; read its "
            "chart-only result with that in mind.",
            "",
        ]
    else:
        lines += [
            "No branch is entirely infeasible in this bank. Branches with some infeasible "
            "levers lose specific (flight, CAS) options only; the violation column says why.",
            "",
        ]
    (out_dir / "exp05_hand_chart_finding.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return {
        "levers": {f"{s}/{b}": dict(c) for (s, b), c in stats.items()},
        "violations": {f"{s}/{b}": dict(c) for (s, b), c in viol.items()},
        "all_infeasible_branches": sorted(bad),
        "hand_chart_only_complete_capture_used": narrow_ok,
        "hand_chart_only_complete_capture_wide": wide_ok,
    }


# ----------------------------------------------------------------------------------------
# Extraction-failure diagnostic (exp04)
# ----------------------------------------------------------------------------------------
def diagnose_extraction_failures(
    bench: Sequence[ArrivalWave],
    free: PolicyRun,
    node: PolicyRun,
    chart: ProcedureChart,
    p1: Phase1Result,
    env: TmaEnvironment,
    sim: StrangetideSimulator,
    kinds: dict[str, str],
    out_dir: Path,
) -> dict[str, Any]:
    cfg = _chart_config()
    failing = [
        w
        for w in bench
        if w.wave_id in free.complete_ids() and w.wave_id not in node.complete_ids()
    ]
    lines = [
        "# Experiment 4: Extraction-failure diagnostic (plan section 6 M1)",
        "",
        "Waves the free sequencer serves but the extracted chart does not serve chart-only "
        f"(turn_in_node, entry_capture_nm={ENTRY_CAPTURE_NM:g}, no fallback). For each: the "
        "failure cause, whether the UNPRUNED chart (`replay_prune=False`) serves it, which "
        "single pruned branch restores it, and whether entry capture is the cause (replay on "
        f"the extracted chart with entry_capture_nm={LARGE_CAPTURE_NM:g}).",
        "",
    ]
    result: dict[str, Any] = {"failing_waves": [w.wave_id for w in failing], "waves": {}}
    if not failing:
        lines += [
            "**No such wave.** Every wave the free sequencer serves is also served chart-only "
            "by the extracted chart, so the diagnostic has nothing to explain.",
            "",
            f"(Free-served waves: {len(free.complete_ids())}; extracted-chart-served waves: "
            f"{len(node.complete_ids())}.) Waves the extracted chart serves chart-only but the "
            "free single solve does not: "
            + (
                ", ".join(f"`{i}`" for i in sorted(node.complete_ids() - free.complete_ids()))
                or "none"
            )
            + ". The chart is built from Phase 1 trajectories, which come from a larger search "
            "than one free solve, so it can serve waves the free solve misses.",
        ]
        (out_dir / "exp04_extraction_failure_diagnostic.md").write_text(
            "\n".join(lines) + "\n", encoding="utf-8"
        )
        return result

    unpruned = extract_chart(p1, env, sim, replay_prune=False, prune_config=cfg, **EXTRACT_KW)
    kept = {b.branch_id for b in chart.branches}
    pruned_ids = [b.branch_id for b in unpruned.branches if b.branch_id not in kept]
    lines += [
        f"Unpruned chart: {unpruned.branch_count} branches "
        f"({', '.join(b.branch_id for b in unpruned.branches)}); extracted (pruned) chart: "
        f"{chart.branch_count}; pruned away: {', '.join(pruned_ids) or 'none'}.",
        "",
    ]
    rows = []
    big = replace(cfg, entry_capture_nm=LARGE_CAPTURE_NM)
    for w in failing:
        base = solve_wave_on_chart(w, chart, env, sim, config=cfg)
        cause = base.feasibility.reasons[0] if base.feasibility.reasons else "n/a"
        unp = solve_wave_on_chart(w, unpruned, env, sim, config=cfg)
        capt = solve_wave_on_chart(w, chart, env, sim, config=big)
        restoring: list[str] = []
        if unp.chart_only_feasible:
            for bid in pruned_ids:
                trial = dataclasses.replace(
                    chart,
                    branches=tuple(
                        b for b in unpruned.branches if b.branch_id in kept or b.branch_id == bid
                    ),
                )
                if solve_wave_on_chart(w, trial, env, sim, config=cfg).chart_only_feasible:
                    restoring.append(bid)
        offs = [
            min(
                (
                    math.hypot(f.entry_x_nm - b.nodes[0].x_nm, f.entry_y_nm - b.nodes[0].y_nm)
                    for b in chart.branches_for(f.entry_fix)
                ),
                default=math.inf,
            )
            for f in w.flights
        ]
        in_cohort = w.wave_id in p1.mm_wave_ids
        rec = {
            "kind": kinds[w.wave_id],
            "in_phase1_cohort": in_cohort,
            "cause": cause,
            "unpruned_serves": bool(unp.chart_only_feasible),
            "single_branch_restores": restoring,
            "large_capture_serves": bool(capt.chart_only_feasible),
            "max_entry_offset_nm": max(offs),
        }
        result["waves"][w.wave_id] = rec
        rows.append(
            [
                f"`{w.wave_id}`",
                kinds[w.wave_id],
                "yes" if in_cohort else "no",
                cause,
                "yes" if unp.chart_only_feasible else "no",
                ", ".join(restoring)
                if restoring
                else ("none" if unp.chart_only_feasible else "n/a"),
                f"{'yes' if capt.chart_only_feasible else 'no'} (max offset {max(offs):.1f} NM)",
            ]
        )
    lines += md_table(
        [
            "Wave",
            "Kind",
            "In Phase 1 MM cohort",
            "Failure cause (feasibility.reasons[0])",
            "Unpruned chart serves",
            "Single pruned branch that restores it",
            f"Serves with entry_capture {LARGE_CAPTURE_NM:g} NM",
        ],
        rows,
    )
    n_burst = sum(1 for w in failing if kinds[w.wave_id] == "burst")
    n_out = sum(1 for w in failing if w.wave_id not in p1.mm_wave_ids)
    lines += [
        "",
        f"{len(failing)} diagnosed wave(s), {n_burst} burst. {n_out} of them were outside the "
        "Phase 1 MM cohort, so the chart never saw their trajectories (extraction failure "
        "cannot be separated from Phase 1 failure for those). "
        + (
            "At least one diagnosed wave is a burst. "
            if n_burst
            else "No diagnosed wave is a burst. "
        )
        + "Single-branch restoration is only tested for waves the unpruned chart serves.",
        "",
    ]
    (out_dir / "exp04_extraction_failure_diagnostic.md").write_text(
        "\n".join(lines) + "\n", encoding="utf-8"
    )
    return result


# ----------------------------------------------------------------------------------------
# Robustness (exp03)
# ----------------------------------------------------------------------------------------
def _seg_dist(pts: np.ndarray, poly: np.ndarray) -> np.ndarray:
    a, b = poly[:-1], poly[1:]
    ab = b - a
    denom = np.maximum(np.einsum("ij,ij->i", ab, ab), 1e-12)
    ap = pts[:, None, :] - a[None, :, :]
    t = np.clip(np.einsum("pij,ij->pi", ap, ab) / denom, 0.0, 1.0)
    proj = a[None, :, :] + t[:, :, None] * ab[None, :, :]
    d = np.hypot(*(pts[:, None, :] - proj).transpose(2, 0, 1))
    return d.min(axis=1)


def geometry_compare(src: ProcedureChart, dst: ProcedureChart) -> list[dict[str, Any]]:
    """For each ``src`` branch: mean/max closest-point distance to the nearest same-stream dst."""
    out = []
    for sb in src.branches:
        sp = branch_polyline(sb)
        best: tuple[float, float, str] | None = None
        for db in dst.branches_for(sb.entry_fix):
            d = _seg_dist(sp, branch_polyline(db))
            cand = (float(d.mean()), float(d.max()), db.branch_id)
            if best is None or cand[0] < best[0]:
                best = cand
        out.append(
            {
                "branch": sb.branch_id,
                "stream": sb.entry_fix,
                "support": sb.support_count,
                "nearest": best[2] if best else None,
                "mean_nm": best[0] if best else math.nan,
                "max_nm": best[1] if best else math.nan,
            }
        )
    return out


def robustness_report(
    bench: Sequence[ArrivalWave],
    base_chart: ProcedureChart,
    base_p1: Phase1Result,
    base_complete: dict[str, bool],
    base_seconds: float,
    seq_cfg: SequencerConfig,
    out_dir: Path,
    log: Callable[[str], None],
) -> dict[str, Any]:
    chart_cfg = _chart_config()
    runs: dict[str, dict[str, Any]] = {
        "baseline": {
            "what": "grid origin (-60,-60) NM, seed 0",
            "p1": base_p1,
            "chart": base_chart,
            "complete": base_complete,
            "seconds": base_seconds,
        }
    }
    variants = {
        "shifted_origin_only": (
            f"grid origin shifted by (+{ROBUST_SHIFT_NM:g}, +{ROBUST_SHIFT_NM:g}) NM; seed 0",
            dict(x_shift_nm=ROBUST_SHIFT_NM, y_shift_nm=ROBUST_SHIFT_NM),
            0,
        ),
        "seed_only": (f"original grid; sequencer seed {ROBUST_SEED}", {}, ROBUST_SEED),
    }
    for key, (what, env_kw, seed) in variants.items():
        log(f"exp03: {key}")
        env_v = make_kdfw_18r_env(cell_nm=2.0, **env_kw)
        sim_v = StrangetideSimulator(env_v)
        t0 = time.perf_counter()
        p1_v = run_phase1(bench, env_v, sim_v, config=P1_CONFIG, seq_config=_seq_config(seed))
        chart_v = extract_chart(p1_v, env_v, sim_v, prune_config=chart_cfg, **EXTRACT_KW)
        runs[key] = {
            "what": what,
            "p1": p1_v,
            "chart": chart_v,
            "complete": chart_only_complete_ids(chart_v, bench, env_v, sim_v, chart_cfg),
            "seconds": time.perf_counter() - t0,
        }
    lines = [
        "# Experiment 3: Robustness, one factor at a time (Codex H10, Gemini M13)",
        "",
        "Three Phase 1 + extraction runs with identical budgets "
        f"(`Phase1Config(explore_iters={P1_CONFIG.explore_iters}, mm_iters={P1_CONFIG.mm_iters}, "
        f"lam_final={P1_CONFIG.lam_final:g})`, the same sequencer setting, the same waves, the "
        "same pruning/replay config). The baseline is the regularized Phase 1 run of exp02. "
        "Each variant changes exactly ONE factor.",
        "",
    ]
    rows = []
    for key, r in runs.items():
        p1 = r["p1"]
        comp = r["complete"]
        rows.append(
            [
                key,
                r["what"],
                p1.mm_status,
                f"{len(p1.mm_wave_ids)}/{len(p1.waves)}",
                ", ".join(short_id(i) for i in p1.excluded_wave_ids) or "none",
                "n/a" if p1.mm_objective_monotone is None else p1.mm_objective_monotone,
                sum(h.n_accepted_updates for h in p1.history if h.stage == "mm"),
                r["chart"].branch_count,
                f"{sum(comp.values())}/{len(comp)}",
                ", ".join(short_id(w) for w, ok in comp.items() if ok) or "none",
                f"{r['seconds']:.0f}",
            ]
        )
    lines += md_table(
        [
            "Run",
            "Changed factor",
            "MM status",
            "MM cohort",
            "Excluded waves",
            "MM monotone",
            "MM updates accepted",
            "Branches",
            "Chart-only complete",
            "Complete waves",
            "Wall (s)",
        ],
        rows,
    )
    lines += [""]
    geo: dict[str, Any] = {}
    for key in ("shifted_origin_only", "seed_only"):
        fwd = geometry_compare(base_chart, runs[key]["chart"])
        bwd = geometry_compare(runs[key]["chart"], base_chart)
        geo[key] = {"baseline_to_variant": fwd, "variant_to_baseline": bwd}
        lines += [
            f"## Geometry: baseline vs `{key}`",
            "",
            "Mean / max closest-point distance (NM) from each branch polyline to the nearest "
            "same-stream branch of the other chart (RF arcs sampled every 0.25 NM).",
            "",
            "Baseline branches -> variant:",
            "",
            *md_table(
                [
                    "Baseline branch",
                    "Stream",
                    "Support",
                    "Nearest variant branch",
                    "Mean (NM)",
                    "Max (NM)",
                ],
                [
                    [
                        f"`{g['branch']}`",
                        g["stream"],
                        g["support"],
                        g["nearest"] or "none",
                        fmt(g["mean_nm"], ".2f"),
                        fmt(g["max_nm"], ".2f"),
                    ]
                    for g in fwd
                ],
            ),
            "",
            "Variant branches -> baseline (a branch with a large distance has no counterpart):",
            "",
            *md_table(
                [
                    "Variant branch",
                    "Stream",
                    "Support",
                    "Nearest baseline branch",
                    "Mean (NM)",
                    "Max (NM)",
                ],
                [
                    [
                        f"`{g['branch']}`",
                        g["stream"],
                        g["support"],
                        g["nearest"] or "none",
                        fmt(g["mean_nm"], ".2f"),
                        fmt(g["max_nm"], ".2f"),
                    ]
                    for g in bwd
                ],
            ),
            "",
        ]
    lines += [
        "## What changed in each run",
        "",
        "- `shifted_origin_only`: only the grid origin moved by half a cell in x and y. Cell "
        "membership, occupancy, penalty and extraction clustering inputs change; trajectories "
        "of the same waves are re-searched from scratch (the Phase 1 loop is stochastic in the "
        "motif archive and exploration).",
        f"- `seed_only`: only the sequencer seed changed (0 -> {ROBUST_SEED}); same grid.",
        "- Sample size is tiny (one bank, one seed per variant): differences between runs "
        "indicate sensitivity but no confidence interval can be given.",
        "",
    ]
    (out_dir / "exp03_robustness_one_factor.md").write_text(
        "\n".join(lines) + "\n", encoding="utf-8"
    )
    return {
        "runs": {
            k: {
                "what": r["what"],
                "mm_status": r["p1"].mm_status,
                "mm_cohort": list(r["p1"].mm_wave_ids),
                "excluded": list(r["p1"].excluded_wave_ids),
                "mm_objectives": list(r["p1"].mm_objectives),
                "mm_monotone": r["p1"].mm_objective_monotone,
                "branches": branch_json(r["chart"]),
                "chart_only_complete": r["complete"],
                "seconds": r["seconds"],
            }
            for k, r in runs.items()
        },
        "geometry": geo,
    }


# ----------------------------------------------------------------------------------------
# Main
# ----------------------------------------------------------------------------------------
def main() -> None:
    global ENTRY_CAPTURE_NM
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--entry-capture-nm",
        type=float,
        default=DEFAULT_ENTRY_CAPTURE_NM,
        help="chart entry capture radius for every chart replay (default %(default)s NM)",
    )
    ENTRY_CAPTURE_NM = ap.parse_args().entry_capture_nm
    t_all = time.perf_counter()
    repo = Path(__file__).resolve().parents[1]
    demand_dir = repo / "data" / "adsb" / "KDFW" / "demand"
    catalog = repo / CATALOG_REL
    stamp = dt.datetime.now().strftime("%Y-%m-%d_%H%M")
    out_dir = new_out_dir(repo, stamp)
    timings: dict[str, float] = {}

    def log(msg: str) -> None:
        print(f"[{time.perf_counter() - t_all:7.1f}s] {msg}", flush=True)

    log(f"output folder {out_dir}")
    days = curated_days(catalog)
    files, excluded_files = curated_demand_files(demand_dir, catalog)
    env = make_kdfw_18r_env(cell_nm=2.0)
    df = load_demand_files(files)
    all_waves = build_waves_from_adsb(
        df, KDFW, "18R", env.frame, max_waves=MAX_WAVES, max_flights=7
    )
    bench, sel_info = select_waves(all_waves)
    kinds = {w.wave_id: w.kind for w in bench}
    sim = StrangetideSimulator(env)
    seq_cfg = _seq_config()
    chart_cfg = _chart_config()
    chart_cfg_dist = _chart_config("turn_in_distance")
    log(f"{len(files)} files, {len(df)} arrivals, {len(all_waves)} windows, bank: {list(kinds)}")

    # ---- manifest (written first so that a failed run still documents its inputs) ----------
    p1_reg_cfg = P1_CONFIG
    p1_abl_cfg = replace(P1_CONFIG, lam_final=LAM_FINAL_ABLATION)
    manifest: dict[str, Any] = {
        "created": dt.datetime.now().isoformat(timespec="seconds"),
        "script": "scripts/run_m1_kdfw_experiment.py",
        "git": {
            "mountaincarve_commit": _git(["rev-parse", "HEAD"], repo),
            "mountaincarve_dirty": bool(_git(["status", "--porcelain"], repo)),
            "mountaincarve_dirty_files": len(_git(["status", "--porcelain"], repo).splitlines()),
            "strangetide_commit": _git(
                ["-C", str(repo.parent / "project-strangetide"), "rev-parse", "HEAD"], repo
            ),
        },
        "input_files": [
            {"path": str(f.relative_to(repo)), "bytes": f.stat().st_size, "sha256": _sha256(f)}
            for f in files
        ],
        "catalog": {
            "path": CATALOG_REL,
            "sha256": _sha256(catalog),
            "curated_local_days": days,
        },
        "excluded_files_present_on_disk": [f.name for f in excluded_files],
        "wave_selection": {
            "max_waves": MAX_WAVES,
            "n_nominal": N_NOMINAL,
            "n_burst": N_BURST,
            "compress_burst_factor": COMPRESS_BURST,
            "n_windows_total": sel_info["n_windows_total"],
            "n_windows_both_streams": sel_info["n_windows_both_streams"],
            "n_natural_nominal_pool": sel_info["n_natural_nominal_pool"],
            "bursts_are_time_compressed": True,
        },
        "waves": [wave_manifest(w, sel_info) for w in bench],
        "env": env_manifest(env),
        "configs": {
            "sequencer": _seq_config(),
            "phase1_regularized": p1_reg_cfg,
            "phase1_ablation_lam0": p1_abl_cfg,
            "chart_sequencer_node": chart_cfg,
            "chart_sequencer_distance": chart_cfg_dist,
            "extract_chart_kwargs": {
                **EXTRACT_KW,
                "other": "library defaults (cluster_tol_nm=4.5, rdp_eps_nm=1.8, rare_frac=0.15, "
                "max_degradation_frac=0.10, max_branches_per_stream=4, max_cas_kt=280, ...)",
                "prune_config": "chart_sequencer_node",
            },
            "polish": {
                "max_evals": POLISH_MAX_EVALS,
                "step_nm": POLISH_STEP_NM,
                "config": "chart_sequencer_node",
            },
            "robustness": {
                "shift_nm": ROBUST_SHIFT_NM,
                "seed": ROBUST_SEED,
                "phase1": p1_reg_cfg,
            },
            "calibration": {"entry_capture_nm_decision": ENTRY_CAPTURE_NM},
        },
    }
    (out_dir / "manifest.json").write_text(
        json.dumps(jsonable(manifest), indent=2), encoding="utf-8"
    )

    # ---- policy 1: free single solve (operational baseline) ---------------------------------
    log("free sequencer")
    t0 = time.perf_counter()
    free_sols = {w.wave_id: solve_wave(w, env, sim, config=seq_cfg) for w in bench}
    timings["free_sequencer_s"] = time.perf_counter() - t0
    free_run = solution_run(
        "Free (single solve)", bench, free_sols, sim, timings["free_sequencer_s"]
    )

    # ---- exp01 -------------------------------------------------------------------------------
    log("exp01 M0")
    m0_json = m0_report(bench, sel_info, env, sim, free_sols, seq_cfg, out_dir, files, days)

    # ---- phase 1: matched ablation (lam_final 0 vs regularized) -----------------------------
    log("phase 1 lam_final = 0 (matched ablation)")
    t0 = time.perf_counter()
    p1_zero = run_phase1(bench, env, sim, config=p1_abl_cfg, seq_config=seq_cfg)
    timings["phase1_lam0_s"] = time.perf_counter() - t0
    log("phase 1 regularized")
    t0 = time.perf_counter()
    p1_reg = run_phase1(bench, env, sim, config=p1_reg_cfg, seq_config=seq_cfg)
    timings["phase1_regularized_s"] = time.perf_counter() - t0
    p1_zero_run = solution_run(
        "Phase 1 (lam_final=0)", bench, p1_zero.solutions, sim, timings["phase1_lam0_s"]
    )
    p1_reg_run = solution_run(
        f"Phase 1 (lam_final={p1_reg_cfg.lam_final:g})",
        bench,
        p1_reg.solutions,
        sim,
        timings["phase1_regularized_s"],
    )

    # ---- charts -----------------------------------------------------------------------------
    log("extract chart")
    t0 = time.perf_counter()
    chart = extract_chart(p1_reg, env, sim, prune_config=chart_cfg, **EXTRACT_KW)
    timings["extract_s"] = time.perf_counter() - t0
    log(f"extracted {chart.branch_count} branches; polishing")
    t0 = time.perf_counter()
    pol = polish_chart(
        chart, bench, env, sim, max_evals=POLISH_MAX_EVALS, step_nm=POLISH_STEP_NM, config=chart_cfg
    )
    timings["polish_s"] = time.perf_counter() - t0
    hand = build_hand_designed_merge_chart(bench, env)

    log("chart replays")
    node_run = chart_run("Extracted chart (turn_in_node)", chart, bench, env, sim, chart_cfg)
    dist_run = chart_run(
        "Extracted chart (turn_in_distance)", chart, bench, env, sim, chart_cfg_dist
    )
    pol_run = chart_run("Polished chart (turn_in_node)", pol.chart, bench, env, sim, chart_cfg)
    hand_run = chart_run("Hand-designed chart (turn_in_node)", hand, bench, env, sim, chart_cfg)
    runs = [free_run, p1_zero_run, p1_reg_run, node_run, dist_run, pol_run, hand_run]
    timings["chart_replays_s"] = sum(r.seconds for r in (node_run, dist_run, pol_run, hand_run))

    # ---- exp02 report -----------------------------------------------------------------------
    log("exp02 report")
    mutual = sorted(set.intersection(*(r.complete_ids() for r in runs)))
    lines = [
        "# Experiment 2: Milestone 1 - policy comparison on KDFW 18R ADS-B waves",
        "",
        f"Bank: {len(bench)} waves ({composition([w.wave_id for w in bench], kinds)}); "
        "burst waves are time-compressed natural windows (see exp01). The chart is extracted "
        "from the same waves it is then replayed on: **in-sample** evaluation only.",
        "",
        "## Policies and budgets",
        "",
        "- One `SequencerConfig` (beam 3, cps 2, 36 candidates, top_k 6, eta_tol 35 s, 1-opt on, "
        "n_alternatives 3, seed 0) is used by the free sequencer and by BOTH Phase 1 runs.",
        "- **Free (single solve)**: the operational baseline (one `solve_wave`, no outer loop).",
        f"- **Phase 1 (lam_final=0)** and **Phase 1 (lam_final={p1_reg_cfg.lam_final:g})**: "
        "identical `Phase1Config` (explore_iters "
        f"{p1_reg_cfg.explore_iters}, mm_iters {p1_reg_cfg.mm_iters}, min_batch_size "
        f"{p1_reg_cfg.min_batch_size}), identical seeds and sequencer; they differ only in "
        "`lam_final`. Differences between them are attributable to the regularization; "
        "differences to Free mix the outer loop (motif reuse, incumbents, 1-opt budget) with "
        "regularization.",
        "- Chart policies use ONE `ChartSequencerConfig` (beam 3, cps 2, "
        f"entry_capture_nm={ENTRY_CAPTURE_NM:g}) for pruning, polish, every replay and the "
        "hand chart; `turn_in_distance` differs only in the mode. Chart numbers are "
        "CHART-ONLY (no fallback). The fallback audit below is a separate replay.",
        "",
        "## Primary gate: completion, fallback and off-chart flights (not fuel/delay)",
        "",
    ]
    rows = []
    for r in runs:
        n_c = len(r.complete_ids())
        if r.is_chart:
            fb_waves = sum(
                1 for w in bench if w.wave_id not in r.complete_ids() and r.audit[w.wave_id][0]
            )
            n_off = sum(r.audit[w.wave_id][1] for w in bench)
            fb, off = fb_waves, n_off
        else:
            fb = off = "n/a (no chart)"
        rows.append(
            [
                r.name,
                f"{n_c}/{len(bench)}",
                len(bench) - n_c,
                fb,
                off,
                r.branch_count if r.branch_count is not None else "-",
            ]
        )
    lines += md_table(
        [
            "Policy",
            "Complete (chart-only for charts)",
            "Incomplete",
            "Waves recovered only by off-chart fallback (audit)",
            "Off-chart flights in audit",
            "Branches",
        ],
        rows,
    )
    consistent = all(ok for r in runs if r.is_chart for (_, _, ok) in r.audit.values())
    lines += [
        "",
        "Fallback audit = `allow_off_chart_fallback=True` replay with the same chart and "
        "config; fallback flights are `off_chart=True`, never counted as chart-only. "
        f"Chart-only outcome identical in both replays: {consistent}.",
        "",
        "## Per-wave outcomes (complete or not, first failure reason)",
        "",
    ]
    rows = []
    for w in bench:
        for r in runs:
            ok = w.wave_id in r.complete_ids()
            fb_txt = "-"
            if r.is_chart and not ok:
                fb_ok, n_off, _ = r.audit[w.wave_id]
                fb_txt = f"recovered off-chart ({n_off} flights)" if fb_ok else "not recovered"
            rows.append(
                [
                    f"`{w.wave_id}`",
                    w.kind,
                    r.name,
                    "yes" if ok else "NO",
                    fb_txt,
                    r.reasons[w.wave_id],
                ]
            )
    lines += md_table(
        ["Wave", "Kind", "Policy", "Complete", "Fallback audit", "First failure reason"], rows
    )
    lines += [
        "",
        "## Paired fuel / delay: mutually complete set (ALL policies)",
        "",
    ]
    if mutual:
        n_b = sum(1 for i in mutual if kinds[i] == "burst")
        lines += [
            f"Set size {len(mutual)}/{len(bench)}: {composition(mutual, kinds)} "
            "(" + ", ".join(f"`{i}`" for i in mutual) + ").",
            "",
        ]
        if n_b == 0:
            lines += [
                "**WARNING: the all-policy mutual set contains NO burst wave. These fuel/delay "
                "numbers say nothing about congested traffic.**",
                "",
            ]
        lines += [*md_table(SCORED_HEADERS, scored_rows(runs, set(mutual), env, kinds)), ""]
    else:
        lines += [
            "**The all-policy intersection is empty** (at least one policy completes no wave "
            "that every other policy completes). No all-policy paired fuel/delay is reported; "
            "see the pairwise tables below.",
            "",
        ]
    lines += [
        "Fuel kg / wave is the TOTAL over the wave's flights; per-flight fuel pools the scored "
        "flights. Delay is FAF time minus nominal FAF time, pooled over flights. n/a = "
        "undefined (no scored wave or no upstream footprint).",
        "",
        "## Paired against the free sequencer (each on its own mutual set)",
        "",
    ]
    pair_json: dict[str, Any] = {}
    for r in runs[1:]:
        blk, pj = paired_block(free_run, r, env, kinds)
        lines += blk
        pair_json[r.name] = pj
    lines += ["## Regularization ablation (Phase 1 lam_final 0 vs regularized)", ""]
    blk, pj = paired_block(p1_zero_run, p1_reg_run, env, kinds)
    lines += blk
    pair_json["ablation_lam0_vs_regularized"] = pj
    lines += [
        "Both runs share every other setting. Occupancy-based columns (upstream cells, "
        "effective cells) are where regularization should show; J_ops excludes the penalty.",
        "",
        "## Phase 1 outer loops",
        "",
        *p1_summary_lines(p1_zero_run.name, p1_zero, timings["phase1_lam0_s"]),
        *p1_summary_lines(p1_reg_run.name, p1_reg, timings["phase1_regularized_s"]),
        "## Charts",
        "",
        *chart_lines(chart, "Extracted chart"),
        *pruning_lines(chart),
        f"### Polish ({POLISH_MAX_EVALS} evals max, step {POLISH_STEP_NM:g} NM, scored on the "
        "whole bank)",
        "",
        f"- Improvements {pol.n_improvements} in {pol.n_evals} evals; candidates rejected for "
        f"new geometry violations: {pol.n_rejected_invalid}.",
        f"- Complete waves {pol.initial_complete_waves} -> {pol.final_complete_waves}; "
        f"initial set {list(pol.initial_complete_wave_ids)}, final set "
        f"{list(pol.final_complete_wave_ids)}.",
        f"- Mean J_ops over complete waves {fmt(pol.initial_mean_j_ops)} -> "
        f"{fmt(pol.final_mean_j_ops)} (the sets can differ, compare only when equal).",
        "",
        *chart_lines(pol.chart, "Polished chart"),
        *chart_lines(hand, "Hand-designed chart"),
        "The hand chart has no extraction or pruning log. See exp05 for its per-branch lever "
        "survival.",
        "",
        "## Timings (s)",
        "",
        ", ".join(f"{k}={v:.1f}" for k, v in timings.items()),
        "",
    ]
    (out_dir / "exp02_m1_policy_comparison.md").write_text(
        "\n".join(lines) + "\n", encoding="utf-8"
    )

    # ---- exp05, exp04 -----------------------------------------------------------------------
    log("exp05 hand chart finding")
    hand_json = hand_chart_report(hand, bench, env, sim, chart_cfg, out_dir)
    log("exp04 diagnostic")
    diag_json = diagnose_extraction_failures(
        bench, free_run, node_run, chart, p1_reg, env, sim, kinds, out_dir
    )

    # ---- exp03 ------------------------------------------------------------------------------
    base_complete = {w.wave_id: w.wave_id in node_run.complete_ids() for w in bench}
    t0 = time.perf_counter()
    robust_json = robustness_report(
        bench,
        chart,
        p1_reg,
        base_complete,
        timings["phase1_regularized_s"] + timings["extract_s"],
        seq_cfg,
        out_dir,
        log,
    )
    timings["robustness_s"] = time.perf_counter() - t0
    timings["total_s"] = time.perf_counter() - t_all

    # ---- summary.json -----------------------------------------------------------------------
    def outcome(r: PolicyRun, w: ArrivalWave) -> dict[str, Any]:
        e = r.eval_of(w.wave_id)
        rec: dict[str, Any] = {
            "complete": e.complete_primary,
            "j_ops": e.j_ops,
            "fuel_kg": e.fuel_kg,
            "mean_delay_s": e.mean_delay_s,
            "delays_s": list(e.delays_s),
            "first_reason": r.reasons[w.wave_id],
        }
        if r.is_chart:
            fb_ok, n_off, same = r.audit[w.wave_id]
            rec |= {
                "fallback_audit_feasible": fb_ok,
                "fallback_audit_off_chart_flights": n_off,
                "fallback_replay_consistent": same,
                "assigned_levers": r.levers.get(w.wave_id),
            }
        return rec

    summary = {
        "output_dir": str(out_dir),
        "entry_capture_nm": ENTRY_CAPTURE_NM,
        "waves": {w.wave_id: {"kind": w.kind, "n_flights": len(w.flights)} for w in bench},
        "policies": {r.name: {w.wave_id: outcome(r, w) for w in bench} for r in runs},
        "complete_counts": {r.name: len(r.complete_ids()) for r in runs},
        "mutual_set_all_policies": mutual,
        "mutual_set_composition": composition(mutual, kinds) if mutual else "empty",
        "pairwise_vs_free": pair_json,
        "phase1": {
            r.name: {
                "mm_status": p.mm_status,
                "mm_cohort": list(p.mm_wave_ids),
                "excluded": list(p.excluded_wave_ids),
                "mm_objective_monotone": p.mm_objective_monotone,
                "mm_objectives_unrounded": list(p.mm_objectives),
                "history": [dataclasses.asdict(h) for h in p.history],
            }
            for r, p in ((p1_zero_run, p1_zero), (p1_reg_run, p1_reg))
        },
        "charts": {
            "extracted": {
                "branches": branch_json(chart),
                "validation": list(chart.validation),
                "unassigned": [dataclasses.asdict(u) for u in chart.unassigned],
                "pruning_log": [dataclasses.asdict(p_) for p_ in chart.pruning_log],
            },
            "polished": {
                "branches": branch_json(pol.chart),
                "validation": list(pol.chart.validation),
                "n_improvements": pol.n_improvements,
                "n_evals": pol.n_evals,
                "initial_complete_wave_ids": list(pol.initial_complete_wave_ids),
                "final_complete_wave_ids": list(pol.final_complete_wave_ids),
            },
            "hand": {"branches": branch_json(hand), "validation": list(hand.validation)},
        },
        "calibration": m0_json,
        "extraction_failure_diagnostic": diag_json,
        "robustness": robust_json,
        "hand_chart_finding": hand_json,
        "timings_s": timings,
    }
    (out_dir / "summary.json").write_text(json.dumps(jsonable(summary), indent=2), encoding="utf-8")

    extra = readme_extra(
        runs,
        env,
        kinds,
        p1_zero,
        p1_reg,
        {"Extracted": chart, "Polished": pol.chart, "Hand": hand},
        hand_json,
        m0_json,
        bench,
    )
    write_readme(
        out_dir,
        stamp,
        bench,
        kinds,
        runs,
        mutual,
        p1_zero,
        p1_reg,
        chart,
        pol.chart,
        hand,
        diag_json,
        robust_json,
        hand_json,
        pair_json,
        timings,
        m0_json,
        extra,
    )
    log(f"done: {out_dir}")


def pair_headline(
    ref: PolicyRun, other: PolicyRun, env: TmaEnvironment, kinds: dict[str, str]
) -> str:
    ids = sorted(ref.complete_ids() & other.complete_ids())
    if not ids:
        return f"{other.name} vs {ref.name}: no wave complete under both."
    a, b = (summarize_policy(r.name, r.evals, env, paired_wave_ids=set(ids)) for r in (ref, other))
    ja, jb = (float(np.mean([e.j_ops for e in r.evals if e.wave_id in ids])) for r in (ref, other))
    return (
        f"{other.name} vs {ref.name} on their mutual set (n={len(ids)}, "
        f"{composition(ids, kinds)}): fuel {fmt(b.mean_fuel_per_flight_kg)} vs "
        f"{fmt(a.mean_fuel_per_flight_kg)} kg/flight, mean delay {fmt(b.mean_delay_s)} vs "
        f"{fmt(a.mean_delay_s)} s, p95 {fmt(b.p95_delay_s)} vs {fmt(a.p95_delay_s)} s, "
        f"mean J_ops {fmt(jb)} vs {fmt(ja)}, upstream cells {b.upstream_occupied_cells} vs "
        f"{a.upstream_occupied_cells}, effective cells {fmt(b.upstream_effective_cells)} vs "
        f"{fmt(a.upstream_effective_cells)}."
    )


def readme_extra(
    runs: Sequence[PolicyRun],
    env: TmaEnvironment,
    kinds: dict[str, str],
    p1_zero: Phase1Result,
    p1_reg: Phase1Result,
    charts: dict[str, ProcedureChart],
    hand_json: dict[str, Any],
    m0_json: dict[str, Any],
    bench: Sequence[ArrivalWave],
) -> list[str]:
    by_name = {r.name: r for r in runs}
    free = runs[0]
    z, g = runs[1], runs[2]
    out = [
        "- Completion (chart-only for charts): "
        + "; ".join(f"{r.name} {len(r.complete_ids())}/{len(bench)}" for r in runs)
        + ". Fallback and off-chart counts are in exp02 and never enter fuel/delay.",
    ]
    for p, label in ((p1_zero, "lam_final=0"), (p1_reg, "regularized")):
        upd = sum(h.n_accepted_updates for h in p.history if h.stage == "mm")
        out.append(
            f"- Phase 1 {label}: MM status `{p.mm_status}`, cohort {len(p.mm_wave_ids)}, "
            f"excluded {', '.join(short_id(i) for i in p.excluded_wave_ids) or 'none'}, "
            f"MM updates accepted {upd}, objective trace "
            f"{', '.join(f'{x:.2f}' for x in p.mm_objectives)}"
            + (" (descent held vacuously)" if upd == 0 else "")
            + "."
        )
    out += [
        "- Matched ablation: " + pair_headline(z, g, env, kinds),
        "- " + pair_headline(free, g, env, kinds),
        "- " + pair_headline(free, by_name["Extracted chart (turn_in_node)"], env, kinds),
    ]
    for nm, ch in charts.items():
        nfit = sum("fit below thresholds" in v for v in ch.validation)
        ncross = sum(v.startswith("crossing_altitude") for v in ch.validation)
        out.append(
            f"- {nm} chart: {ch.branch_count} branches, {nfit} below the fit thresholds, "
            f"{ncross} crossing-altitude violations, {len(ch.unassigned)} unassigned flights "
            f"({len(ch.validation)} validation entries)."
        )
    cases = [c for c in m0_json["cases"] if c["case"] == "leaders+floor"]
    n_miss = sum(1 for c in cases if c["result"].best_feasible_in_topk is False)
    out.append(
        f"- Calibration (production-equivalent, {len(cases)} flights): best truly feasible "
        f"candidate outside the top-K in {n_miss} of {len(cases)} cases; per-case false-rejection "
        "rates are in exp01."
    )
    used = hand_json["hand_chart_only_complete_capture_used"]
    wide = hand_json["hand_chart_only_complete_capture_wide"]
    dead = hand_json["all_infeasible_branches"]
    dead_txt = (
        "never flyable: " + ", ".join(f"`{b}`" for b in dead)
        if dead
        else "every branch has flyable levers"
    )
    out.append(
        f"- Hand chart: chart-only complete {sum(used.values())}/{len(used)} at capture "
        f"{ENTRY_CAPTURE_NM:g} NM and {sum(wide.values())}/{len(wide)} at "
        f"{_hand_alt_capture_nm():g} NM (its IF is the bank-median entry, some flights are "
        f"farther than {DEFAULT_ENTRY_CAPTURE_NM:g} NM); {dead_txt} (exp05)."
    )
    return out


def write_readme(
    out_dir: Path,
    stamp: str,
    bench: Sequence[ArrivalWave],
    kinds: dict[str, str],
    runs: Sequence[PolicyRun],
    mutual: Sequence[str],
    p1_zero: Phase1Result,
    p1_reg: Phase1Result,
    chart: ProcedureChart,
    pol_chart: ProcedureChart,
    hand: ProcedureChart,
    diag: dict[str, Any],
    robust: dict[str, Any],
    hand_json: dict[str, Any],
    pair_json: dict[str, Any],
    timings: dict[str, float],
    m0_json: dict[str, Any],
    extra: Sequence[str] = (),
) -> None:
    n = len(bench)
    comp_txt = "; ".join(f"{r.name} {len(r.complete_ids())}/{n}" for r in runs)
    pair_txt = "; ".join(
        f"{name}: {pj['ids'].__len__()} ({pj['composition']})" for name, pj in pair_json.items()
    )
    rb = robust["runs"]
    rb_txt = "; ".join(
        f"{k}: {v['mm_status']}, cohort {len(v['mm_cohort'])}, {len(v['branches'])} branches, "
        f"chart-only {sum(v['chart_only_complete'].values())}/{len(v['chart_only_complete'])}"
        for k, v in rb.items()
    )
    cal_cases = [c for c in m0_json["cases"] if c["case"] == "leaders+floor"]
    true_n = sum(c["result"].n_true_feasible for c in cal_cases)
    surv_n = sum(c["result"].n_feasible_in_prescreen for c in cal_cases)
    mutual_txt = f"{len(mutual)}/{n} ({composition(mutual, kinds)})" if mutual else f"empty (0/{n})"
    diag_txt = (
        f"{len(diag['failing_waves'])} wave(s) served by free but not by the extracted chart"
        if diag["failing_waves"]
        else "no wave is served by free and missed by the extracted chart"
    )
    lines = [
        f"# KDFW 18R Milestone 0 and Milestone 1 batch ({stamp})",
        "",
        "Real KDFW Runway 18R two-stream (NW + SW) ADS-B windows from the curated seasonal "
        "days, evaluated through Strangetide. Reproduce: "
        "`. .\\scripts\\env.ps1; uv run --no-sync python scripts\\run_m1_kdfw_experiment.py"
        + (
            ""
            if ENTRY_CAPTURE_NM == DEFAULT_ENTRY_CAPTURE_NM
            else f" --entry-capture-nm {ENTRY_CAPTURE_NM:g}"
        )
        + "`. "
        "Inputs, git commits, every config and the selected waves are in `manifest.json`; "
        "per-wave, per-policy numbers, MM traces, chart node coordinates and lever audits are in "
        "`summary.json`.",
        "",
        "| Experiment | Report | Headline |",
        "| :--- | :--- | :--- |",
        "| M0 | [exp01_m0_calibration.md](exp01_m0_calibration.md) | Wave bank, unperturbed "
        f"direct-flight pressure, Stage 1 calibration (production-equivalent: {surv_n} of "
        f"{true_n} truly feasible candidates survive Stage 1 over the leaders+floor cases) |",
        "| M1 policies | [exp02_m1_policy_comparison.md](exp02_m1_policy_comparison.md) | "
        f"Complete waves: {comp_txt}. All-policy mutual set: {mutual_txt}. Pairwise vs free "
        f"(n, composition): {pair_txt}. |",
        "| Robustness | [exp03_robustness_one_factor.md](exp03_robustness_one_factor.md) | "
        f"{rb_txt} |",
        "| Extraction diagnostic | "
        "[exp04_extraction_failure_diagnostic.md](exp04_extraction_failure_diagnostic.md) | "
        f"{diag_txt} |",
        "| Hand chart | [exp05_hand_chart_finding.md](exp05_hand_chart_finding.md) | "
        "Branches with no flyable lever: "
        f"{', '.join(hand_json['all_infeasible_branches']) or 'none'} |",
        "",
        "## Key results",
        "",
        *extra,
        f"- Wave bank: {n} waves ({composition([w.wave_id for w in bench], kinds)}), bursts "
        f"time-compressed x{COMPRESS_BURST}. Phase 1 regularized: MM status "
        f"`{p1_reg.mm_status}`, cohort {len(p1_reg.mm_wave_ids)}/{n}, monotone "
        f"{p1_reg.mm_objective_monotone}; lam_final=0 ablation: `{p1_zero.mm_status}`, cohort "
        f"{len(p1_zero.mm_wave_ids)}/{n}, monotone {p1_zero.mm_objective_monotone}.",
        f"- Charts: extracted {chart.branch_count} branches, polished {pol_chart.branch_count}, "
        f"hand {hand.branch_count}. Chart numbers are chart-only with "
        f"entry_capture_nm={ENTRY_CAPTURE_NM:g} "
        + (
            "(the default 6.0 NM leaves a NW flight uncovered: NW entry scatter reaches 8.7 NM)."
            if ENTRY_CAPTURE_NM == DEFAULT_ENTRY_CAPTURE_NM
            else f"(SENSITIVITY RUN: the main batch uses {DEFAULT_ENTRY_CAPTURE_NM:g} NM; a wider "
            "radius lets a flight join a branch from farther off its charted IF, a looser "
            "reading of chart-only)."
        ),
        f"- Wall time {timings['total_s'] / 60:.1f} min.",
        "",
        "## What is NOT established",
        "",
        f"- **Sample size**: {n} waves (one bank, one run per setting, 5-7 flights each). No "
        "confidence intervals; differences of a few percent are noise-level.",
        "- **In-sample**: charts are extracted from, polished on and replayed on the same "
        "waves. This measures whether a chart can reproduce its own training traffic, not "
        "whether it generalizes. No held-out waves were used.",
        "- **Paired set**: fuel/delay are compared only on waves complete under both policies "
        "(all-policy intersection, plus per-policy sets against the free sequencer). The paired "
        "tables state n_scored and how many are bursts; if a table holds no burst, it says "
        "nothing about congested traffic. Policies that complete fewer waves are not "
        "penalized in the fuel/delay columns: read completion first.",
        "- **Bursts are synthetic in timing** (compressed windows, gaps ~25-40 s), probably "
        "harsher than any observed traffic; a free-sequencer failure there may reflect that, "
        "not weakness of a method.",
        "- **Phase 1 cohort**: MM and charts only see the MM cohort; excluded waves are listed "
        "in exp02. When `mm_status` is `subset` the descent claim covers the subset only.",
        "- **Regularization effect**: the matched lam_final 0 vs regularized comparison is one "
        "seed on one bank; the free-vs-Phase 1 gap also mixes in the outer loop.",
        "- **Robustness**: one variant per factor, one seed; geometry distances indicate "
        "sensitivity, not variance.",
        (
            "- Hand-designed chart is handicapped by unflyable branches ("
            + ", ".join(f"`{b}`" for b in hand_json["all_infeasible_branches"])
            + ", exp05), so it is not a strong human baseline."
            if hand_json["all_infeasible_branches"]
            else "- Hand-designed chart: every branch is flyable (exp05), but it is one simple "
            "untuned design (nominal + one bypass per stream, IF at the bank-median entry, no "
            "altitude profile), not an expert-built procedure."
        ),
        "- Entry points are projected onto a 38 NM circle, winds are a fixed 200/12 kt, wake "
        "classes are a deterministic hash of icao24 (not the real aircraft types).",
        "",
    ]
    (out_dir / "README.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
