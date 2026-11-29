"""Hourly download of raw OpenSky state vectors around an airport.

One Trino query per UTC hour against ``state_vectors_data4`` (partition-pruned on
``hour``), restricted to a lat/lon box around the airport, with stale positions
dropped and each aircraft thinned to one sample per ``sample_s`` seconds. All
traffic in the box is kept (arrivals, departures, overflights); arrivals are
picked out afterwards by :mod:`mountaincarve.adsb.demand`.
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

SCHEMA_VERSION = 1

# OpenSky units: lat/lon deg, velocity m/s, heading deg true, vertrate m/s,
# baro/geo altitude m, time / lastposupdate epoch s.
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
        ("vertrate", pa.float64()),
        ("onground", pa.bool_()),
        ("squawk", pa.string()),
        ("lastposupdate", pa.float64()),
    ]
)


@dataclass(frozen=True)
class StatesRequest:
    """Query parameters. Stored with each file; a file is reused only if they match."""

    lat_min: float
    lat_max: float
    lon_min: float
    lon_max: float
    sample_s: int = 5
    max_pos_age_s: int = 15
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
    cols = ", ".join(STATES_SCHEMA.names)
    filtered = f"""
        SELECT {cols}
        FROM state_vectors_data4
        WHERE hour = {hour}
          AND lat BETWEEN {req.lat_min} AND {req.lat_max}
          AND lon BETWEEN {req.lon_min} AND {req.lon_max}
          AND lastposupdate IS NOT NULL
          AND time - lastposupdate <= {req.max_pos_age_s}"""
    if req.sample_s <= 1:
        return f"{filtered}\n        ORDER BY icao24, time".strip()
    # Keep the latest row per aircraft per sample_s bucket (robust to missing seconds).
    return f"""
SELECT {cols}
FROM (
    SELECT *, row_number() OVER (
        PARTITION BY icao24, time / {req.sample_s} ORDER BY time DESC) AS rn
    FROM ({filtered}
    ) AS f
) AS s
WHERE rn = 1
ORDER BY icao24, time""".strip()


def rows_to_table(columns: list[str], rows: Iterable[tuple]) -> pa.Table:
    data = {name: [] for name in STATES_SCHEMA.names}
    idx = [columns.index(name) for name in STATES_SCHEMA.names]
    for row in rows:
        for name, i in zip(STATES_SCHEMA.names, idx, strict=True):
            data[name].append(row[i])
    data["callsign"] = [c.strip() if isinstance(c, str) else c for c in data["callsign"]]
    return pa.table(data, schema=STATES_SCHEMA)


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
