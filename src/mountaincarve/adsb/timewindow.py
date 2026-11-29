"""Time-window parsing and UTC hour/day enumeration.

Storage is partitioned in UTC (OpenSky's ``hour`` partition is UTC epoch hours).
CLI times are interpreted in the airport's local timezone unless they carry an
offset, so ``--start 2026-04-01`` means local midnight at the airport.
"""

from __future__ import annotations

import datetime as dt
from zoneinfo import ZoneInfo

UTC = dt.UTC
HOUR_S = 3_600
DAY_S = 86_400


def parse_time(value: str, tz: ZoneInfo) -> dt.datetime:
    """Parse an ISO date or datetime; naive values are local to ``tz``. Returns UTC."""
    parsed = dt.datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=tz)
    return parsed.astimezone(UTC)


def resolve_window(start: str, end: str | None, tz: ZoneInfo) -> tuple[dt.datetime, dt.datetime]:
    """Half-open UTC window ``[start, end)``. A missing ``end`` means one local day after start."""
    t0 = parse_time(start, tz)
    if end is None:
        local0 = t0.astimezone(tz)
        # Add a calendar day in local time (23 or 25 h across DST changes).
        t1 = (local0.replace(tzinfo=None) + dt.timedelta(days=1)).replace(tzinfo=tz).astimezone(UTC)
    else:
        t1 = parse_time(end, tz)
    if t1 <= t0:
        raise ValueError(f"end ({t1.isoformat()}) must be after start ({t0.isoformat()})")
    return t0, t1


def utc_hours(t0: dt.datetime, t1: dt.datetime) -> list[int]:
    """Epoch-second starts of every UTC hour overlapping ``[t0, t1)``."""
    first = int(t0.timestamp()) // HOUR_S * HOUR_S
    last = int(t1.timestamp())
    return list(range(first, last, HOUR_S))


def utc_days(t0: dt.datetime, t1: dt.datetime) -> list[dt.date]:
    """UTC calendar dates overlapping ``[t0, t1)``."""
    first = int(t0.timestamp()) // DAY_S * DAY_S
    last = int(t1.timestamp())
    return [dt.datetime.fromtimestamp(d, UTC).date() for d in range(first, last, DAY_S)]


def day_start(day: dt.date) -> int:
    return int(dt.datetime(day.year, day.month, day.day, tzinfo=UTC).timestamp())


def iso_hour(hour: int) -> str:
    return dt.datetime.fromtimestamp(hour, UTC).strftime("%Y-%m-%dT%H")
