"""Route-graph Phase 2 extraction experiment on real KDFW ADS-B waves.

Stages (each cached as a pickle under ``<out>/cache/`` so Phase 2 can be iterated without
re-running Phase 1):

  - ``phase1``: Phase 1 on the rung's training bank (same settings as
    ``run_scaling_experiments.py``).
  - ``legacy``: the branch-list extraction (``extract_chart`` + altitude deconfliction),
    kept as the paired baseline.
  - ``extract``: only the route-graph extraction (``extract_route_graph``), cached.
  - ``graph``: the route-graph extraction and its evaluation against the acceptance gates
    (``route_graph_report.py``).

Writes ``output/YYYY-MM-DD_HHMM_<name>/`` with a ``README.md`` catalog and one markdown
report per experiment. Incomplete/infeasible waves and off-chart interventions are reported
separately from fuel, delay, and ``J_ops`` metrics (plan §3.2).
"""

from __future__ import annotations

import argparse
import datetime as dt
import pickle
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from run_scaling_experiments import RUNGS, _split_train_test_waves  # noqa: E402

from mountaincarve.adsb.airports import KDFW  # noqa: E402
from mountaincarve.adsb.waves import (  # noqa: E402
    ALL_CORNER_STREAMS,
    KDFW_QUADRANT_ENTRY_CAPTURE_NM,
    build_multi_runway_waves_from_adsb,
    load_all_demand,
    make_kdfw_env,
)
from mountaincarve.chart.extract import deconflict_crossing_altitudes, extract_chart  # noqa: E402
from mountaincarve.chart.sequencer import ChartSequencerConfig  # noqa: E402
from mountaincarve.inner.sequencer import SequencerConfig  # noqa: E402
from mountaincarve.inner.simulator import StrangetideSimulator  # noqa: E402
from mountaincarve.outer.phase1 import run_phase1  # noqa: E402
from mountaincarve.outer.schedule import Phase1Config  # noqa: E402


def _load(path: Path):
    with path.open("rb") as fh:
        return pickle.load(fh)


def _dump(obj, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("wb") as fh:
        pickle.dump(obj, fh, protocol=pickle.HIGHEST_PROTOCOL)
    tmp.replace(path)


def prepare(rung: str, args: argparse.Namespace, repo: Path):
    """Environment, simulator and the deterministic train / held-out wave split."""
    spec = RUNGS[rung]
    env = make_kdfw_env(spec.runways, cell_nm=args.cell_nm)
    df = load_all_demand(repo / "data" / "adsb" / "KDFW" / "demand")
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
    train, test = _split_train_test_waves(
        all_waves,
        env=env,
        n_train_nom=args.n_train_nom,
        n_train_burst=args.n_train_burst,
        n_test_nom=args.n_test_nom,
        n_test_burst=args.n_test_burst,
    )
    return spec, env, StrangetideSimulator(env), train, test


def chart_config(args: argparse.Namespace) -> ChartSequencerConfig:
    return ChartSequencerConfig(
        turn_in_mode="turn_in_node", beam_width=2, cps=2, entry_capture_nm=args.entry_capture_nm
    )


def stage_phase1(rung: str, args: argparse.Namespace, repo: Path, cache: Path):
    path = cache / f"phase1_{rung}.pkl"
    if path.is_file():
        return _load(path)
    _spec, env, sim, train, _test = prepare(rung, args, repo)
    p1_cfg = Phase1Config(
        explore_iters=args.explore_iters,
        mm_iters=args.mm_iters,
        lam_final=args.lam_final,
        min_batch_size=min(args.min_batch, len(train)),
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
    t0 = time.perf_counter()
    p1 = run_phase1(train, env, sim, config=p1_cfg, seq_config=seq_cfg)
    wall = time.perf_counter() - t0
    print(f"[phase1] {rung}: feasible {len(p1.feasible_wave_ids)}/{len(train)} in {wall:.0f}s", flush=True)
    out = {"phase1": p1, "wall_s": wall}
    _dump(out, path)
    return out


def stage_legacy(rung: str, args: argparse.Namespace, repo: Path, cache: Path, p1):
    path = cache / f"legacy_{rung}.pkl"
    if path.is_file():
        return _load(path)
    _spec, env, sim, train, _test = prepare(rung, args, repo)
    cfg = chart_config(args)
    t0 = time.perf_counter()
    raw = extract_chart(
        p1,
        env,
        sim,
        name=f"{rung}_legacy_raw",
        replay_prune=True,
        turn_in_mode="turn_in_node",
        prune_config=cfg,
        deconflict_crossings=False,
    )
    dec = deconflict_crossing_altitudes(
        raw,
        env,
        sim=sim,
        waves=[w for w in train if w.wave_id in p1.feasible_wave_ids],
        seq_config=cfg,
    )
    dec = type(dec)(**{**dec.__dict__, "name": f"{rung}_legacy_deconflicted"})
    wall = time.perf_counter() - t0
    print(f"[legacy] {rung}: {dec.branch_count} branches in {wall:.0f}s", flush=True)
    out = {"raw": raw, "deconflicted": dec, "wall_s": wall}
    _dump(out, path)
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--name", default="route_graph_extraction")
    ap.add_argument("--out", default=None, help="existing batch folder to reuse (keeps its cache)")
    ap.add_argument("--rungs", nargs="+", default=["north_triple"], choices=list(RUNGS))
    ap.add_argument("--stages", nargs="+", default=["phase1", "legacy", "graph"],
                    choices=["phase1", "legacy", "extract", "graph"],
                    help="'extract' only builds and caches the route-graph chart; 'graph' also "
                         "evaluates it and writes the report (needs the legacy cache)")
    ap.add_argument("--n-train-nom", type=int, default=7)
    ap.add_argument("--n-train-burst", type=int, default=7)
    ap.add_argument("--n-test-nom", type=int, default=8)
    ap.add_argument("--n-test-burst", type=int, default=8)
    ap.add_argument("--entry-capture-nm", type=float, default=KDFW_QUADRANT_ENTRY_CAPTURE_NM)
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
    if args.out:
        out_dir = Path(args.out)
        out_dir = out_dir if out_dir.is_absolute() else repo / out_dir
    else:
        stamp = dt.datetime.now().strftime("%Y-%m-%d_%H%M")
        out_dir = repo / "output" / f"{stamp}_{args.name}"
    cache = out_dir / "cache"
    cache.mkdir(parents=True, exist_ok=True)

    for rung in args.rungs:
        p1 = stage_phase1(rung, args, repo, cache)["phase1"] if "phase1" in args.stages else None
        if "legacy" in args.stages:
            if p1 is None:
                p1 = _load(cache / f"phase1_{rung}.pkl")["phase1"]
            stage_legacy(rung, args, repo, cache, p1)
        if "extract" in args.stages:
            from route_graph_report import build_graph_chart

            from mountaincarve.chart.graph import RouteGraphConfig

            _spec, env, sim, _train, _test = prepare(rung, args, repo)
            build_graph_chart(rung, _load(cache / f"phase1_{rung}.pkl")["phase1"], env, sim,
                              chart_config(args), RouteGraphConfig(), cache)
        if "graph" in args.stages:
            from route_graph_report import run_graph_stage

            run_graph_stage(rung, args, repo, out_dir, cache)


if __name__ == "__main__":
    main()
