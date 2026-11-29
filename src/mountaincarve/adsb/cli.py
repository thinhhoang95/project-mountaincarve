"""``mountaincarve-adsb``: download OpenSky ADS-B around an airport and derive arrival demand.

Examples (times are airport-local unless they carry an offset; ``--end`` is exclusive
and defaults to one local day after ``--start``)::

    uv run mountaincarve-adsb download --start 2026-04-01
    uv run mountaincarve-adsb download --start 2026-04-01 --end 2026-04-03 --sample-s 5
    uv run mountaincarve-adsb demand --start 2026-04-01 --entry-radius-nm 40
    uv run mountaincarve-adsb status --start 2026-04-01
"""

from __future__ import annotations

import argparse
import logging
import sys
from dataclasses import fields
from pathlib import Path
from zoneinfo import ZoneInfo

from mountaincarve.adsb.airports import get_airport
from mountaincarve.adsb.demand import DemandParams, compute_demand_day, demand_meta
from mountaincarve.adsb.states import StatesRequest, build_states_query, download_states, is_current
from mountaincarve.adsb.store import AdsbStore, default_data_dir, read_meta
from mountaincarve.adsb.timewindow import iso_hour, resolve_window, utc_days, utc_hours

log = logging.getLogger("mountaincarve.adsb")


def _window_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--airport", default="KDFW", help="ICAO code (default: KDFW)")
    p.add_argument("--start", required=True, help="ISO date/datetime, airport-local if naive")
    p.add_argument("--end", help="exclusive end (default: start + 1 local day)")
    p.add_argument("--tz", help="IANA timezone for naive times (default: the airport's)")
    p.add_argument(
        "--data-dir", type=Path, default=None,
        help="data root (default: $MOUNTAINCARVE_DATA_DIR or ./data)",
    )
    p.add_argument("-v", "--verbose", action="store_true")


def _states_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--radius-nm", type=float, default=60.0,
                   help="half-size of the download box around the airport (default: 60)")
    p.add_argument("--sample-s", type=int, default=10,
                   help="one state per aircraft every N seconds (default: 10; 1 = all)")
    p.add_argument("--ceiling-ft", type=int, default=30_000,
                   help="drop states above this altitude (default: 30000; 0 = no ceiling)")
    p.add_argument("--max-pos-age-s", type=int, default=15,
                   help="drop positions older than N s at the state time (default: 15)")


def _demand_args(p: argparse.ArgumentParser) -> None:
    d = DemandParams()
    p.add_argument("--entry-radius-nm", type=float, default=d.entry_radius_nm,
                   help=f"entry circle around the airport (default: {d.entry_radius_nm:g})")
    p.add_argument("--lookback-h", type=int, default=d.lookback_h,
                   help=f"hours before each UTC day scanned for entries (default: {d.lookback_h})")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="mountaincarve-adsb", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)

    dl = sub.add_parser("download", help="fetch hourly state vectors, then compute demand")
    _window_args(dl)
    _states_args(dl)
    _demand_args(dl)
    dl.add_argument("--force", action="store_true", help="re-download hours already on disk")
    dl.add_argument("--no-demand", action="store_true", help="skip the demand step")
    dl.add_argument("--dry-run", action="store_true",
                    help="print the plan and the first query; touch nothing")

    dm = sub.add_parser("demand", help="(re)compute demand from state files already on disk")
    _window_args(dm)
    _demand_args(dm)

    st = sub.add_parser("status", help="show which hours and demand days are on disk")
    _window_args(st)
    _states_args(st)
    return parser


def _setup(args: argparse.Namespace):
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        datefmt="%H:%M:%S",
    )
    for noisy in ("urllib3", "trino"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    airport = get_airport(args.airport)
    tz = ZoneInfo(args.tz or airport.timezone)
    t0, t1 = resolve_window(args.start, args.end, tz)
    store = AdsbStore(args.data_dir or default_data_dir(), airport.icao)
    log.info(
        "%s  %s -> %s local (%s -> %s UTC)  store: %s",
        airport.icao, t0.astimezone(tz).isoformat(), t1.astimezone(tz).isoformat(),
        t0.isoformat(), t1.isoformat(), store.root,
    )
    return airport, t0, t1, store


def _states_request(args: argparse.Namespace, airport) -> StatesRequest:
    return StatesRequest.around(airport, args.radius_nm, sample_s=args.sample_s,
                                max_pos_age_s=args.max_pos_age_s, ceiling_ft=args.ceiling_ft)


def _demand_params(args: argparse.Namespace) -> DemandParams:
    names = {f.name for f in fields(DemandParams)}
    return DemandParams(**{k: v for k, v in vars(args).items() if k in names})


def _run_demand(args, airport, t0, t1, store) -> None:
    params = _demand_params(args)
    total = 0
    for day in utc_days(t0, t1):
        result = compute_demand_day(store, airport, day, params)
        if result is None:
            log.warning("demand %s: no state files for that UTC day", day)
            continue
        arrivals, meta = result
        total += len(arrivals)
        log.info(
            "demand %s: %d arrivals (%d with entry not observed), %d hours missing -> %s",
            day, len(arrivals), meta["entry_unobserved"], len(meta["hours_missing"]),
            store.demand_path(day),
        )
        if len(arrivals):
            log.info("  by runway: %s", arrivals["runway"].value_counts().sort_index().to_dict())
    log.info("demand total: %d arrivals", total)


def cmd_download(args: argparse.Namespace) -> int:
    airport, t0, t1, store = _setup(args)
    hours = utc_hours(t0, t1)
    req = _states_request(args, airport)
    if args.dry_run:
        todo = [h for h in hours if args.force or not is_current(store, h, req)]
        print(f"{len(hours)} UTC hours in window, {len(todo)} to download; request: {req}")
        if todo:
            print(f"-- query for {iso_hour(todo[0])}Z:\n{build_states_query(todo[0], req)}")
        return 0
    if args.entry_radius_nm > args.radius_nm:
        log.warning("entry radius %.0f NM exceeds the download box %.0f NM: entries will not "
                    "be observed", args.entry_radius_nm, args.radius_nm)

    from mountaincarve.adsb.opensky import OpenSkyAuthError, OpenSkyTrino

    try:
        runner = OpenSkyTrino.discover()
    except OpenSkyAuthError as exc:
        log.error("%s", exc)
        return 2
    try:
        counts = download_states(runner, store, hours, req, force=args.force)
    except OpenSkyAuthError as exc:
        log.error("%s", exc)
        return 2
    log.info("states: %s", counts)
    if not args.no_demand:
        _run_demand(args, airport, t0, t1, store)
    return 1 if counts["failed"] else 0


def cmd_demand(args: argparse.Namespace) -> int:
    airport, t0, t1, store = _setup(args)
    _run_demand(args, airport, t0, t1, store)
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    airport, t0, t1, store = _setup(args)
    req = _states_request(args, airport)
    hours = utc_hours(t0, t1)
    have, stale, missing, rows = [], [], [], 0
    for h in hours:
        meta = read_meta(store.states_path(h))
        if meta is None:
            missing.append(h)
        elif is_current(store, h, req):
            have.append(h)
            rows += meta.get("rows", 0)
        else:
            stale.append(h)
    print(f"states: {len(have)}/{len(hours)} hours current ({rows:,} rows), "
          f"{len(stale)} with different request params, {len(missing)} missing")
    for label, hs in (("missing", missing), ("different params", stale)):
        if hs:
            print(f"  {label}: " + ", ".join(iso_hour(h) + "Z" for h in hs))
    for day in utc_days(t0, t1):
        meta = demand_meta(store, day)
        if meta is None:
            print(f"demand {day}: not computed")
        else:
            print(f"demand {day}: {meta['arrivals']} arrivals, "
                  f"{meta['entry_unobserved']} entry not observed, "
                  f"{len(meta['hours_missing'])} hours missing (computed {meta['computed_at']})")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    handler = {"download": cmd_download, "demand": cmd_demand, "status": cmd_status}[args.command]
    try:
        return handler(args)
    except (KeyError, ValueError) as exc:
        log.error("%s", exc)
        return 2


if __name__ == "__main__":
    sys.exit(main())
