"""Gradual multi-entry and multi-runway scaling experiments on real KDFW ADS-B waves.

Supports the gradual scaling ladder:
  - ``18r_4entry``:   Rung 1 — Single runway 18R, all 4 entry points (NW, SW, NE, SE)
  - ``south_dual``:   Rung 2 — South-flow dual parallels (18R + 17C), all 4 entry points
  - ``south_triple``: Rung 3 — South-flow triple parallels (18R + 17C + 17L), all 4 entry points
  - ``north_dual``:   Rung 4 — North-flow dual parallels (36L + 35C), all 4 entry points
  - ``north_triple``: Rung 5 — North-flow triple parallels (36L + 35C + 35R), all 4 entry points

Writes ``output/YYYY-MM-DD_HHMM_<name>/`` with a ``README.md`` catalog, one markdown
report per rung, and ``monitor/<rung>/`` snapshots for the live dashboard.
Incomplete/infeasible waves and off-chart interventions are always reported separately
from fuel, delay, and ``J_ops`` metrics (plan §3.2).
"""

from __future__ import annotations

import argparse
import datetime as dt
import math
import time
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from mountaincarve.adsb.airports import KDFW
from mountaincarve.adsb.waves import (
    ALL_CORNER_STREAMS,
    KDFW_QUADRANT_ENTRY_CAPTURE_NM,
    build_multi_runway_waves_from_adsb,
    load_all_demand,
    make_kdfw_env,
)
from mountaincarve.chart.extract import deconflict_crossing_altitudes, extract_chart
from mountaincarve.chart.sequencer import (
    ChartSequencerConfig,
    build_hand_designed_merge_chart,
    solve_wave_on_chart,
)
from mountaincarve.env import (
    ArrivalFlight,
    ArrivalWave,
    WindSpec,
    count_coaltitude_crossings,
)
from mountaincarve.inner.sequencer import SequencerConfig
from mountaincarve.inner.simulator import StrangetideSimulator
from mountaincarve.metrics import build_policy_eval, summarize_policy
from mountaincarve.monitor import RunRecorder
from mountaincarve.outer.phase1 import run_phase1
from mountaincarve.outer.schedule import Phase1Config


@dataclass(frozen=True)
class RungSpec:
    key: str
    label: str
    runways: tuple[str, ...]
    min_flights: int
    max_flights: int
    min_active_runways: int
    min_active_streams: int
    wind: WindSpec


# KDFW-specific scaling ladder: runway configurations (South flow then North flow)
# and prevailing winds. To port to another airport, replace RUNGS and make_kdfw_env.
RUNGS: dict[str, RungSpec] = {
    "18r_4entry": RungSpec(
        key="18r_4entry",
        label="Rung 1: KDFW 18R (1 runway, all 4 entries NW/SW/NE/SE)",
        runways=("18R",),
        min_flights=6,
        max_flights=6,
        min_active_runways=1,
        min_active_streams=4,
        wind=WindSpec(from_deg=200.0, speed_kt=12.0),
    ),
    "south_dual": RungSpec(
        key="south_dual",
        label="Rung 2: KDFW South Dual Parallels (18R + 17C, all 4 entries)",
        runways=("18R", "17C"),
        min_flights=8,
        max_flights=8,
        min_active_runways=2,
        min_active_streams=4,
        wind=WindSpec(from_deg=200.0, speed_kt=12.0),
    ),
    "south_triple": RungSpec(
        key="south_triple",
        label="Rung 3: KDFW South Triple Parallels (18R + 17C + 17L, all 4 entries)",
        runways=("18R", "17C", "17L"),
        min_flights=10,
        max_flights=10,
        min_active_runways=3,
        min_active_streams=4,
        wind=WindSpec(from_deg=200.0, speed_kt=12.0),
    ),
    "north_dual": RungSpec(
        key="north_dual",
        label="Rung 4: KDFW North Dual Parallels (36L + 35C, all 4 entries)",
        runways=("36L", "35C"),
        min_flights=8,
        max_flights=8,
        min_active_runways=2,
        min_active_streams=4,
        wind=WindSpec(from_deg=20.0, speed_kt=12.0),
    ),
    "north_triple": RungSpec(
        key="north_triple",
        label="Rung 5: KDFW North Triple Parallels (36L + 35C + 35R, all 4 entries)",
        runways=("36L", "35C", "35R"),
        min_flights=10,
        max_flights=10,
        min_active_runways=3,
        min_active_streams=4,
        wind=WindSpec(from_deg=20.0, speed_kt=12.0),
    ),
}


def _fmt(v: float | None, spec: str = ".1f") -> str:
    if v is None or not math.isfinite(v):
        return "n/a"
    return format(v, spec)


def _compress_wave(w: ArrivalWave, prefix: str, idx: int, factor: float) -> ArrivalWave:
    flights = tuple(
        ArrivalFlight(
            flight_id=f.flight_id,
            entry_fix=f.entry_fix,
            entry_time_s=round(f.entry_time_s * factor, 1),
            entry_x_nm=f.entry_x_nm,
            entry_y_nm=f.entry_y_nm,
            entry_alt_ft=f.entry_alt_ft,
            entry_cas_kt=f.entry_cas_kt,
            wake=f.wake,
            aircraft_type=f.aircraft_type,
            entry_heading_deg=f.entry_heading_deg,
            runway=f.runway,
        )
        for f in w.flights
    )
    span = max(1.0, flights[-1].entry_time_s - flights[0].entry_time_s)
    mean_gap = span / max(1, len(flights) - 1)
    meta = dict(w.source_meta)
    meta["mean_gap_s"] = round(mean_gap, 1)
    meta["compressed_by"] = factor
    return ArrivalWave(
        wave_id=f"{prefix}_{idx:02d}_{w.wave_id}",
        flights=flights,
        wind=w.wind,
        kind="burst" if factor < 1.0 else "nominal",
        source_meta=meta,
    )


def _split_train_test_waves(
    waves: list[ArrivalWave],
    *,
    env,
    n_train_nom: int,
    n_train_burst: int,
    n_test_nom: int,
    n_test_burst: int,
    compress_burst_factor: float = 0.75,
) -> tuple[list[ArrivalWave], list[ArrivalWave]]:
    """Deterministic disjoint train/test split matched in pressure and flow coverage.

    Airport-agnostic: ensures every ``(entry_fix, runway)`` flow appearing in at least
    two distinct waves of the pool is represented in the training bank before filling
    remaining slots, so rare cross-airport flows are not silently zero-shot in test.
    """
    by_gap = sorted(
        waves,
        key=lambda w: (
            float(w.source_meta.get("per_rwy_gap_s", w.source_meta.get("mean_gap_s", 120.0))),
            w.wave_id,
        ),
    )
    def _interleave_split(pool: list[ArrivalWave], n_tr: int, n_te: int):
        tr, te = [], []
        for w in pool:
            if len(tr) < n_tr and (len(tr) <= len(te) or len(te) >= n_te):
                tr.append(w)
            elif len(te) < n_te:
                te.append(w)
            if len(tr) >= n_tr and len(te) >= n_te:
                break
        return tr, te

    n_b_need = n_train_burst + n_test_burst
    burst_pool = list(by_gap[:n_b_need])
    nom_pool = list(by_gap[n_b_need:])

    train_b_raw, test_b_raw = _interleave_split(burst_pool, n_train_burst, n_test_burst)

    n_n_need = n_train_nom + n_test_nom
    step = max(1, len(nom_pool) // max(1, n_n_need))
    nom_sub = list(nom_pool[::step][:n_n_need])
    if len(nom_sub) < n_n_need:
        seen_sub = {w.wave_id for w in nom_sub}
        nom_sub.extend(w for w in nom_pool if w.wave_id not in seen_sub)
        nom_sub = nom_sub[:n_n_need]
    train_n_raw, test_n_raw = _interleave_split(nom_sub, n_train_nom, n_test_nom)

    def _flows(w: ArrivalWave) -> set[str]:
        return {env.stream_key(f.entry_fix, f.runway) for f in w.flights}

    # Check if any flow present in test is completely absent from train; if so, swap
    # a same-kind wave containing that flow into train (keeping strict disjointness).
    train_flows = set().union(*(_flows(w) for w in train_b_raw + train_n_raw))
    test_flows = set().union(*(_flows(w) for w in test_b_raw + test_n_raw))
    missing = sorted(test_flows - train_flows)
    used_ids = {w.wave_id for w in train_b_raw + train_n_raw + test_b_raw + test_n_raw}
    unused = [w for w in by_gap if w.wave_id not in used_ids]
    for mflow in missing:
        # Prefer pulling an unused wave containing mflow to replace the last train nominal
        donor = next((w for w in unused if mflow in _flows(w)), None)
        if donor is not None and train_n_raw:
            unused.remove(donor)
            train_n_raw[-1] = donor
            used_ids.add(donor.wave_id)
            train_flows |= _flows(donor)
            continue
        # Otherwise swap one test wave carrying mflow with a redundant train wave of same kind
        for tr_list, te_list in ((train_n_raw, test_n_raw), (train_b_raw, test_b_raw)):
            t_idx = next((i for i, w in enumerate(te_list) if mflow in _flows(w)), None)
            if t_idx is not None and len(tr_list) >= 2:
                tr_list[-1], te_list[t_idx] = te_list[t_idx], tr_list[-1]
                train_flows |= _flows(tr_list[-1])
                break

    train = [
        _compress_wave(w, "train_burst", k, compress_burst_factor)
        for k, w in enumerate(train_b_raw)
    ] + [
        _compress_wave(w, "train_nom", k, 1.0) for k, w in enumerate(train_n_raw)
    ]
    test = [
        _compress_wave(w, "test_burst", k, compress_burst_factor)
        for k, w in enumerate(test_b_raw)
    ] + [
        _compress_wave(w, "test_nom", k, 1.0) for k, w in enumerate(test_n_raw)
    ]
    # Verify strict disjointness on source timestamps
    tr_t0 = {w.source_meta.get("t0_unix") for w in train}
    te_t0 = {w.source_meta.get("t0_unix") for w in test}
    assert tr_t0.isdisjoint(te_t0), "Train/test waves overlap!"
    return train, test


def _eval_chart_on_waves(
    chart,
    waves: list[ArrivalWave],
    env,
    sim: StrangetideSimulator,
    cfg: ChartSequencerConfig,
) -> dict:
    evals = []
    sols = []
    cross_total = 0
    for w in waves:
        sol = solve_wave_on_chart(w, chart, env, sim, config=cfg)
        sols.append(sol)
        evals.append(
            build_policy_eval(
                w,
                sol.trajectories,
                sim,
                complete_primary=sol.chart_only_feasible,
                feasible_with_fallback=sol.feasible_with_fallback,
                n_off_chart=sol.n_off_chart_interventions,
                j_ops=sol.j_ops,
            )
        )
        if sol.chart_only_feasible:
            cross_total += count_coaltitude_crossings(
                list(sol.trajectories.values()),
                vertical_thresh_ft=env.vertical_sep_ft,
                exclude_final_nm=env.faf_gate.min_stabilized_nm + 0.5,
                env=env,
            )
    summary = summarize_policy(chart.name, evals, env)
    nom_ok = sum(
        1 for w, s in zip(waves, sols, strict=True) if w.kind != "burst" and s.chart_only_feasible
    )
    nom_tot = sum(1 for w in waves if w.kind != "burst")
    burst_ok = sum(
        1 for w, s in zip(waves, sols, strict=True) if w.kind == "burst" and s.chart_only_feasible
    )
    burst_tot = sum(1 for w in waves if w.kind == "burst")
    complete_jops = [s.j_ops for s in sols if s.chart_only_feasible]
    return {
        "summary": summary,
        "sols": sols,
        "evals": evals,
        "nom_ok": nom_ok,
        "nom_tot": nom_tot,
        "burst_ok": burst_ok,
        "burst_tot": burst_tot,
        "mean_j_ops": float(np.mean(complete_jops)) if complete_jops else math.nan,
        "cross_total": cross_total,
        "cross_per_wave": cross_total / len(complete_jops) if complete_jops else math.nan,
    }


def run_rung(
    spec: RungSpec,
    df,
    out_dir: Path,
    exp_idx: int,
    args: argparse.Namespace,
) -> dict:
    print(f"\n=== {spec.label} ===", flush=True)
    env = make_kdfw_env(spec.runways, cell_nm=args.cell_nm)
    all_waves = build_multi_runway_waves_from_adsb(
        df,
        KDFW,
        spec.runways,
        env.frame,
        allowed_streams=ALL_CORNER_STREAMS,
        min_flights=spec.min_flights,
        max_flights=spec.max_flights,
        max_waves=120,
        min_active_runways=spec.min_active_runways,
        min_active_streams=spec.min_active_streams,
        wind=spec.wind,
    )
    if len(all_waves) < (args.n_train_nom + args.n_train_burst + args.n_test_nom + args.n_test_burst):
        raise RuntimeError(
            f"{spec.key}: only {len(all_waves)} candidate waves found; "
            "lower train/test counts or min_active_streams"
        )
    train_waves, test_waves = _split_train_test_waves(
        all_waves,
        env=env,
        n_train_nom=args.n_train_nom,
        n_train_burst=args.n_train_burst,
        n_test_nom=args.n_test_nom,
        n_test_burst=args.n_test_burst,
    )
    train_flows = Counter(env.stream_key(f.entry_fix, f.runway) for w in train_waves for f in w.flights)
    test_flows = Counter(env.stream_key(f.entry_fix, f.runway) for w in test_waves for f in w.flights)
    print(
        f"  Waves: {len(train_waves)} train, {len(test_waves)} disjoint held-out test "
        f"(pool={len(all_waves)})",
        flush=True,
    )
    print(f"  Train flows: {dict(sorted(train_flows.items()))}", flush=True)
    print(f"  Test flows:  {dict(sorted(test_flows.items()))}", flush=True)

    sim = StrangetideSimulator(env)
    p1_cfg = Phase1Config(
        explore_iters=args.explore_iters,
        mm_iters=args.mm_iters,
        lam_final=args.lam_final,
        min_batch_size=min(args.min_batch, len(train_waves)),
    )
    seq_cfg = SequencerConfig(
        beam_width=args.beam_width,
        cps=2,
        n_candidates=args.n_candidates,
        top_k=args.top_k,
        eta_tol_s=35.0,
        run_1opt=True,
        seed=args.seed,
    )
    # KDFW-specific entry_capture_nm: KDFW entry streams are broad 90-deg corner-post
    # quadrants (p90 spread up to 8.6 NM from median on the 38 NM ring), so use
    # KDFW_QUADRANT_ENTRY_CAPTURE_NM (10.0 NM) rather than the 6.0 NM point-fix default.
    chart_cfg = ChartSequencerConfig(
        turn_in_mode="turn_in_node",
        beam_width=2,
        cps=2,
        entry_capture_nm=args.entry_capture_nm,
    )

    t0 = time.perf_counter()
    mon_dir = out_dir / "monitor" / spec.key
    with RunRecorder(mon_dir, name=spec.label, sim=sim, meta={"rung": spec.key, **vars(args)}) as rec:
        p1 = run_phase1(train_waves, env, sim, config=p1_cfg, seq_config=seq_cfg, observer=rec)
        rec.set_status("phase2_extract")
        rec.note("Phase 2: extracting raw merge-tree chart")
        chart_raw = extract_chart(
            p1,
            env,
            sim,
            name=f"{spec.key}_raw",
            replay_prune=True,
            turn_in_mode="turn_in_node",
            prune_config=chart_cfg,
            deconflict_crossings=False,
        )
        chart_dec = deconflict_crossing_altitudes(
            chart_raw,
            env,
            sim=sim,
            waves=[w for w in train_waves if w.wave_id in p1.feasible_wave_ids],
            seq_config=chart_cfg,
        )
        chart_dec = type(chart_dec)(**{**chart_dec.__dict__, "name": f"{spec.key}_deconflicted"})
        rec.log_chart(chart_dec, "extracted_deconflicted")
    wall_p12 = time.perf_counter() - t0

    hand_chart = build_hand_designed_merge_chart(train_waves, env, name=f"{spec.key}_hand_baseline")

    print(
        f"  Phase 1+2 done in {wall_p12:.1f}s: P1 feasible {len(p1.feasible_wave_ids)}/{len(train_waves)}, "
        f"MM={p1.mm_status} (monotone={p1.mm_objective_monotone}), branches={chart_dec.branch_count}",
        flush=True,
    )

    # Evaluate In-Sample and Held-Out (Raw, Deconflicted, and Hand-Designed Baseline)
    in_raw = _eval_chart_on_waves(chart_raw, train_waves, env, sim, chart_cfg)
    in_dec = _eval_chart_on_waves(chart_dec, train_waves, env, sim, chart_cfg)
    ho_raw = _eval_chart_on_waves(chart_raw, test_waves, env, sim, chart_cfg)
    ho_dec = _eval_chart_on_waves(chart_dec, test_waves, env, sim, chart_cfg)
    ho_hand = _eval_chart_on_waves(hand_chart, test_waves, env, sim, chart_cfg)

    raw_cross_viols = sum(1 for m in chart_raw.validation if m.startswith("crossing_altitude:"))
    dec_cross_viols = sum(1 for m in chart_dec.validation if m.startswith("crossing_altitude:"))
    alt_constrained_wps = sum(
        1
        for b in chart_dec.branches
        for nd in b.nodes
        if nd.alt_min_ft is not None or nd.alt_max_ft is not None
    )
    n_singletons = sum(1 for b in chart_dec.branches if b.support_count <= 1)

    report_name = f"exp{exp_idx:02d}_{spec.key}.md"
    lines = [
        f"# Experiment {exp_idx}: {spec.label}",
        "",
        f"- **Runways**: {', '.join(spec.runways)} "
        f"(independent parallel final waiver: `{env.independent_parallel_sep_nm}` NM; "
        f"{'KDFW FAA >= 0.71 NM rule active' if env.independent_parallel_sep_nm else 'single-runway / disabled'})",
        f"- **Entry points**: {', '.join(ALL_CORNER_STREAMS)} (all 4 active in every wave)",
        f"- **Waves**: {len(train_waves)} train ({args.n_train_nom}N + {args.n_train_burst}B), "
        f"{len(test_waves)} disjoint held-out ({args.n_test_nom}N + {args.n_test_burst}B), "
        f"{spec.min_flights}-{spec.max_flights} flights/wave.",
        f"- **Config**: explore_iters={args.explore_iters}, mm_iters={args.mm_iters}, "
        f"lam_final={args.lam_final}, cell_nm={args.cell_nm}, beam={args.beam_width}, "
        f"n_candidates={args.n_candidates}, top_k={args.top_k}, seed={args.seed}.",
        f"- **Phase 1+2 wall time**: {wall_p12:.1f} s; MM status: `{p1.mm_status}`, "
        f"monotone: **{p1.mm_objective_monotone}**.",
        f"- **Monitor dir**: `monitor/{spec.key}/`",
        "",
        "## 1. Flow Coverage (Train vs Held-Out)",
        "",
        "| Stream | Train Flights | Held-Out Flights | Extracted Branches |",
        "| :--- | :---: | :---: | :---: |",
    ]
    all_keys = sorted(set(train_flows) | set(test_flows))
    for k in all_keys:
        n_br = sum(1 for b in chart_dec.branches if env.stream_key(b.entry_fix, b.runway) == k)
        lines.append(f"| `{k}` | {train_flows.get(k, 0)} | {test_flows.get(k, 0)} | {n_br} |")

    lines += [
        "",
        "## 2. Incomplete / Infeasible Waves & Off-Chart Interventions (Reported Separately)",
        "",
        f"- **Phase 1 train feasible**: {len(p1.feasible_wave_ids)}/{len(train_waves)} "
        f"(excluded from MM cohort: {', '.join(p1.excluded_wave_ids) or 'none'}; "
        f"off-chart: {sum(s.feasibility.n_off_chart for s in p1.solutions.values())}).",
        f"- **In-sample chart-only complete**: Raw {in_raw['summary'].n_complete}/{len(train_waves)} "
        f"(incomplete={in_raw['summary'].n_incomplete}, off-chart={in_raw['summary'].n_off_chart_flights}), "
        f"Deconflicted {in_dec['summary'].n_complete}/{len(train_waves)} "
        f"(incomplete={in_dec['summary'].n_incomplete}, off-chart={in_dec['summary'].n_off_chart_flights}).",
        f"- **Held-out chart-only complete**:",
        f"  - Raw extracted: **{ho_raw['summary'].n_complete}/{len(test_waves)}** "
        f"({ho_raw['nom_ok']}/{ho_raw['nom_tot']} N, {ho_raw['burst_ok']}/{ho_raw['burst_tot']} B; "
        f"incomplete={ho_raw['summary'].n_incomplete}, off-chart={ho_raw['summary'].n_off_chart_flights})",
        f"  - Deconflicted extracted: **{ho_dec['summary'].n_complete}/{len(test_waves)}** "
        f"({ho_dec['nom_ok']}/{ho_dec['nom_tot']} N, {ho_dec['burst_ok']}/{ho_dec['burst_tot']} B; "
        f"incomplete={ho_dec['summary'].n_incomplete}, off-chart={ho_dec['summary'].n_off_chart_flights})",
        f"  - Hand-designed baseline: **{ho_hand['summary'].n_complete}/{len(test_waves)}** "
        f"({ho_hand['nom_ok']}/{ho_hand['nom_tot']} N, {ho_hand['burst_ok']}/{ho_hand['burst_tot']} B; "
        f"incomplete={ho_hand['summary'].n_incomplete}, off-chart={ho_hand['summary'].n_off_chart_flights})",
        "",
        "## 3. Operational Quality on Held-Out Test Set (Completed Waves Only)",
        "",
        "| Policy | Complete | Mean Fuel/Wave (kg) | Mean Fuel/Flight (kg) | Mean Delay (s) | P95 Delay (s) | Mean `J_ops` | In-Wave Crossings/Wave |",
        "| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |",
    ]
    for pname, res in (
        ("Extracted (Raw)", ho_raw),
        ("Extracted (Deconflicted)", ho_dec),
        ("Hand-Designed Baseline", ho_hand),
    ):
        sm = res["summary"]
        lines.append(
            f"| {pname} | {sm.n_complete}/{sm.n_waves} | {_fmt(sm.mean_fuel_kg)} "
            f"| {_fmt(sm.mean_fuel_per_flight_kg)} | {_fmt(sm.mean_delay_s)} "
            f"| {_fmt(sm.p95_delay_s)} | {_fmt(res['mean_j_ops'])} | {_fmt(res['cross_per_wave'])} |"
        )

    lines += [
        "",
        "## 4. Extracted Chart Structure & Validation",
        "",
        f"- **Branches**: {chart_dec.branch_count} (singletons={n_singletons}, unassigned source flights={len(chart_dec.unassigned)})",
        f"- **Crossing altitude violations**: Raw {raw_cross_viols} -> Deconflicted **{dec_cross_viols}** "
        f"(altitude-constrained waypoints added: {alt_constrained_wps})",
        "",
        "| Branch | Entry | Runway | Support | Legs | Edge Sup | Turn Sup | Max Dev (NM) |",
        "| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |",
    ]
    for b in chart_dec.branches:
        lines.append(
            f"| `{b.branch_id}` | {b.entry_fix} | {b.runway or spec.runways[0]} | {b.support_count} "
            f"| {b.n_legs} | {_fmt(b.transition_support, '.2f')} | {_fmt(b.turn_support, '.2f')} "
            f"| {_fmt(b.max_dev_nm, '.2f')} |"
        )

    # Failure diagnostics on held-out deconflicted
    failed_ho = [
        (w.wave_id, "; ".join(s.feasibility.reasons[:2]))
        for w, s in zip(test_waves, ho_dec["sols"], strict=True)
        if not s.chart_only_feasible
    ]
    if failed_ho:
        lines += ["", "### Held-Out Incomplete Waves (Deconflicted Chart)", ""]
        for wid, why in failed_ho:
            lines.append(f"- `{wid}`: {why}")

    lines += [
        "",
        "## 5. Phase 1 Convergence History",
        "",
        "| Iter | Stage | Eval | Feas | Infeas | Updates | Mean `J_ops` | Penalty Excess | Total Obj | Rel dRho |",
        "| :---: | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |",
    ]
    for h in p1.history:
        lines.append(
            f"| {h.iteration} | {h.stage} | {h.n_waves_eval} | {h.n_feasible} | {h.n_infeasible} "
            f"| {h.n_accepted_updates} | {_fmt(h.mean_j_ops)} | {_fmt(h.penalty_excess)} "
            f"| {_fmt(h.total_objective)} | {h.rel_rho_change:.4f} |"
        )

    (out_dir / report_name).write_text("\n".join(lines) + "\n", encoding="utf-8")
    return {
        "spec": spec,
        "report": report_name,
        "wall_s": wall_p12,
        "p1_feas": f"{len(p1.feasible_wave_ids)}/{len(train_waves)}",
        "mm_mono": p1.mm_objective_monotone,
        "branches": chart_dec.branch_count,
        "singletons": n_singletons,
        "unassigned": len(chart_dec.unassigned),
        "raw_cross_viols": raw_cross_viols,
        "dec_cross_viols": dec_cross_viols,
        "alt_wps": alt_constrained_wps,
        "in_dec": f"{in_dec['summary'].n_complete}/{len(train_waves)}",
        "ho_raw": ho_raw,
        "ho_dec": ho_dec,
        "ho_hand": ho_hand,
        "n_test": len(test_waves),
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--name", default="multi_entry_runway_scaling")
    ap.add_argument(
        "--rungs",
        nargs="+",
        default=["18r_4entry", "south_dual"],
        choices=list(RUNGS.keys()),
    )
    ap.add_argument("--n-train-nom", type=int, default=7)
    ap.add_argument("--n-train-burst", type=int, default=7)
    ap.add_argument("--n-test-nom", type=int, default=8)
    ap.add_argument("--n-test-burst", type=int, default=8)
    ap.add_argument(
        "--entry-capture-nm",
        type=float,
        default=KDFW_QUADRANT_ENTRY_CAPTURE_NM,
        help="KDFW-specific default (10.0 NM) for 90-deg quadrant streams; use 6.0 NM for point fixes",
    )
    ap.add_argument("--cell-nm", type=float, default=2.0)
    ap.add_argument("--explore-iters", type=int, default=10)
    ap.add_argument("--mm-iters", type=int, default=6)
    ap.add_argument("--lam-final", type=float, default=12.0)
    ap.add_argument("--min-batch", type=int, default=6)
    ap.add_argument("--beam-width", type=int, default=2)
    ap.add_argument("--n-candidates", type=int, default=44)
    ap.add_argument("--top-k", type=int, default=5)
    ap.add_argument("--seed", type=int, default=0)
    args = ap.parse_args()

    repo = Path(__file__).resolve().parents[1]
    df = load_all_demand(repo / "data" / "adsb" / "KDFW" / "demand")
    stamp = dt.datetime.now().strftime("%Y-%m-%d_%H%M")
    out_dir = repo / "output" / f"{stamp}_{args.name}"
    out_dir.mkdir(parents=True, exist_ok=True)

    results = []
    for idx, key in enumerate(args.rungs, start=1):
        results.append(run_rung(RUNGS[key], df, out_dir, idx, args))

    readme = [
        f"# Multi-Entry & Multi-Runway Gradual Scaling Batch ({stamp})",
        "",
        "Gradual scaling on real KDFW ADS-B waves with all 4 corner-post entry points (`NW`, `SW`, `NE`, `SE`) active simultaneously.",
        "Multi-runway parallel configs use the KDFW-specific FAA simultaneous independent parallel final separation rule (`independent_parallel_sep_nm = 0.71` NM ≈ 4,300 ft once both aircraft are established on distinct parallel finals; standard 3 NM / 1,000 ft everywhere else including turn-on; per-runway FAF wake time spacing and per-runway CPS).",
        "Incomplete/infeasible waves and off-chart interventions are reported separately from fuel, delay, and `J_ops` metrics (plan §3.2).",
        "",
        "## 1. Completion, Structure & Validation Summary",
        "",
        "| Rung | Report | Wall (s) | P1 Feas (MM Mono) | Branches (Sing / Unass) | Cross Viols (Raw -> Dec) | In-Sample Complete | Held-Out Complete (Dec vs Hand, Off-chart) |",
        "| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: |",
    ]
    for r in results:
        ho_d = r["ho_dec"]
        ho_h = r["ho_hand"]
        readme.append(
            f"| {r['spec'].label} | [{r['report']}]({r['report']}) | {r['wall_s']:.1f} "
            f"| {r['p1_feas']} ({r['mm_mono']}) | {r['branches']} ({r['singletons']} / {r['unassigned']}) "
            f"| {r['raw_cross_viols']} -> **{r['dec_cross_viols']}** | {r['in_dec']} "
            f"| **{ho_d['summary'].n_complete}/{r['n_test']}** (off={ho_d['summary'].n_off_chart_flights}) "
            f"vs Hand {ho_h['summary'].n_complete}/{r['n_test']} |"
        )

    readme += [
        "",
        "## 2. Held-Out Operational Quality (Completed Waves Only, Deconflicted Extracted vs Hand Baseline)",
        "",
        "| Rung | Extracted Complete | Fuel/Flight (kg) | Mean Delay (s) | Mean `J_ops` | Crossings/Wave | Hand Complete | Hand Mean `J_ops` |",
        "| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |",
    ]
    for r in results:
        hd = r["ho_dec"]
        hh = r["ho_hand"]
        readme.append(
            f"| `{r['spec'].key}` | {hd['summary'].n_complete}/{r['n_test']} "
            f"| {_fmt(hd['summary'].mean_fuel_per_flight_kg)} | {_fmt(hd['summary'].mean_delay_s)} "
            f"| {_fmt(hd['mean_j_ops'])} | {_fmt(hd['cross_per_wave'])} "
            f"| {hh['summary'].n_complete}/{r['n_test']} | {_fmt(hh['mean_j_ops'])} |"
        )

    (out_dir / "README.md").write_text("\n".join(readme) + "\n", encoding="utf-8")
    print(f"\nWrote batch catalog: {out_dir / 'README.md'}", flush=True)


if __name__ == "__main__":
    main()
