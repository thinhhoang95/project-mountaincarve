"""Hourly download of raw OpenSky state vectors around an airport.

One Trino query per UTC hour against ``state_vectors_data4``, kept deliberately
simple per the OpenSky Trino guide (https://openskynetwork.github.io/opensky-api/trino.html):
partition filter on ``hour``, plain column predicates, no joins/windows/ORDER BY.

- box of ``radius_nm`` around the airport, airborne only, below ``ceiling_ft``;
- stale vectors dropped (``time - lastcontact <= 15`` and position age);
- one sample per aircraft every ``sample_s`` seconds via ``time % sample_s = 0``
  (state vectors are stored every second);
- only the columns demand needs, rounded server-side to shrink the transfer.

The server-side scan of one hour is cheap (~1-10 s CPU); wall time is dominated
by transferring the result, so payload size is what the defaults minimize.
Rows are sorted locally (``icao24``, ``time``) before writing.
"""

from __future__ import annotations

import datetime as dt
import logging
import math
import time
from collections.abc import Iterable
from dataclasses import asdict, dataclass

import pyarrow as pa

from mountaincarve.adsb.airports import Airport
from mountaincarve.adsb.opensky import OpenSkyAuthError, QueryRunner
from mountaincarve.adsb.store import AdsbStore, read_meta, write_table
from mountaincarve.adsb.timewindow import UTC, iso_hour

log = logging.getLogger(__name__)

SCHEMA_VERSION = 2

# OpenSky units: lat/lon deg (rounded to 1e-5, ~1 m), baro/geo altitude m,
# velocity (ground speed) m/s, heading deg true, time epoch s.
STATES_SCHEMA = pa.schema(
    [
        ("time", pa.int64()),
        ("icao24", pa.string()),
        ("callsign", pa.string()),
        ("lat", pa.float64()),
        ("lon", pa.float64()),
        ("baroaltitude", pa.float64()),
        ("geoaltitude", pa.float64()),
        ("velocity", pa.float64()),
        ("heading", pa.float64()),
    ]
)

# Server-side expression per column (rounding cuts the JSON payload roughly in half).
_SELECT = {
    "time": "time",
    "icao24": "icao24",
    "callsign": "trim(callsign)",
    "lat": "round(lat, 5)",
    "lon": "round(lon, 5)",
    "baroaltitude": "round(baroaltitude, 1)",
    "geoaltitude": "round(geoaltitude, 1)",
    "velocity": "round(velocity, 1)",
    "heading": "round(heading, 1)",
}


@dataclass(frozen=True)
class StatesRequest:
    """Query parameters. Stored with each file; a file is reused only if they match."""

    lat_min: float
    lat_max: float
    lon_min: float
    lon_max: float
    sample_s: int = 10
    max_pos_age_s: int = 15
    ceiling_ft: int = 30_000  # 0 disables; KDFW arrivals cross 50 NM at <= ~24,000 ft
    schema_version: int = SCHEMA_VERSION

    @classmethod
    def around(cls, airport: Airport, radius_nm: float, **kwargs: int) -> StatesRequest:
        dlat = radius_nm / 60.0
        dlon = dlat / math.cos(math.radians(airport.lat))
        return cls(
            lat_min=round(airport.lat - dlat, 4),
            lat_max=round(airport.lat + dlat, 4),
            lon_min=round(airport.lon - dlon, 4),
            lon_max=round(airport.lon + dlon, 4),
            **kwargs,
        )


def build_states_query(hour: int, req: StatesRequest) -> str:
    cols = ",\n       ".join(f"{expr} AS {name}" for name, expr in _SELECT.items())
    where = [
        f"hour = {hour}",
        f"lat BETWEEN {req.lat_min} AND {req.lat_max}",
        f"lon BETWEEN {req.lon_min} AND {req.lon_max}",
        "onground = false",
        "time - lastcontact <= 15",
        f"time - lastposupdate <= {req.max_pos_age_s}",
    ]
    if req.sample_s > 1:
        where.append(f"time % {req.sample_s} = 0")
    if req.ceiling_ft > 0:
        ceiling_m = round(req.ceiling_ft * 0.3048)
        where.append(f"coalesce(baroaltitude, geoaltitude, 0) <= {ceiling_m}")
    clauses = "\n  AND ".join(where)
    return f"SELECT {cols}\nFROM state_vectors_data4\nWHERE {clauses}"


def rows_to_table(columns: list[str], rows: Iterable[tuple]) -> pa.Table:
    data = {name: [] for name in STATES_SCHEMA.names}
    idx = [columns.index(name) for name in STATES_SCHEMA.names]
    for row in rows:
        for name, i in zip(STATES_SCHEMA.names, idx, strict=True):
            data[name].append(row[i])
    data["callsign"] = [c.strip() or None if isinstance(c, str) else c for c in data["callsign"]]
    table = pa.table(data, schema=STATES_SCHEMA)
    return table.sort_by([("icao24", "ascending"), ("time", "ascending")])


def is_current(store: AdsbStore, hour: int, req: StatesRequest) -> bool:
    meta = read_meta(store.states_path(hour))
    return meta is not None and meta.get("request") == asdict(req)


def download_states(
    runner: QueryRunner,
    store: AdsbStore,
    hours: list[int],
    req: StatesRequest,
    force: bool = False,
) -> dict[str, int]:
    """Fetch every hour not already on disk with the same request. Returns counts."""
    counts = {"downloaded": 0, "skipped": 0, "failed": 0, "rows": 0}
    now_hour = int(time.time()) // 3600 * 3600
    for n, hour in enumerate(hours, 1):
        tag = f"[{n}/{len(hours)}] {iso_hour(hour)}Z"
        if hour >= now_hour:
            log.warning("%s is not over yet; skipping", tag)
            counts["skipped"] += 1
            continue
        if not force and is_current(store, hour, req):
            log.info("%s already downloaded", tag)
            counts["skipped"] += 1
            continue
        t_start = time.monotonic()
        try:
            columns, rows = runner.run(build_states_query(hour, req))
        except OpenSkyAuthError:
            raise  # bad credentials fail every hour; stop instead of hammering the login
        except Exception as exc:
            log.error("%s failed: %s", tag, str(exc).splitlines()[0][:300])
            counts["failed"] += 1
            continue
        table = rows_to_table(columns, rows)
        meta = {
            "kind": "states",
            "icao": store.icao,
            "hour": hour,
            "hour_utc": iso_hour(hour),
            "request": asdict(req),
            "rows": table.num_rows,
            "downloaded_at": dt.datetime.now(UTC).isoformat(timespec="seconds"),
            "source": "opensky trino minio.osky.state_vectors_data4",
        }
        write_table(store.states_path(hour), table, meta)
        counts["downloaded"] += 1
        counts["rows"] += table.num_rows
        log.info("%s %d rows (%.0fs)", tag, table.num_rows, time.monotonic() - t_start)
    return counts
