"""On-disk layout of the ADS-B data store (all partitions are UTC).

::

    <data_dir>/adsb/<ICAO>/
        states/<YYYY-MM-DD>/<YYYY-MM-DD>T<HH>.parquet   raw state vectors, one file per UTC hour
        demand/<YYYY-MM-DD>.parquet                     one row per arrival landing that UTC day

Every file carries its provenance as JSON under the parquet schema metadata key
``mountaincarve``. Files are written to ``*.tmp`` and renamed, so a file that exists
is complete; an hour with no traffic is an empty (zero-row) file, not a missing one.
"""

from __future__ import annotations

import datetime as dt
import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq

from mountaincarve.adsb.timewindow import UTC

META_KEY = b"mountaincarve"
DEFAULT_DATA_DIR_ENV = "MOUNTAINCARVE_DATA_DIR"


def default_data_dir() -> Path:
    """``$MOUNTAINCARVE_DATA_DIR`` if set, else ``./data``."""
    return Path(os.environ.get(DEFAULT_DATA_DIR_ENV, "data"))


@dataclass(frozen=True)
class AdsbStore:
    data_dir: Path
    icao: str

    @property
    def root(self) -> Path:
        return self.data_dir / "adsb" / self.icao.upper()

    def states_path(self, hour: int) -> Path:
        t = dt.datetime.fromtimestamp(hour, UTC)
        return self.root / "states" / f"{t:%Y-%m-%d}" / f"{t:%Y-%m-%dT%H}.parquet"

    def demand_path(self, day: dt.date) -> Path:
        return self.root / "demand" / f"{day:%Y-%m-%d}.parquet"


def write_table(path: Path, table: pa.Table, meta: dict[str, Any]) -> None:
    """Atomically write ``table`` with ``meta`` stored in the schema metadata."""
    path.parent.mkdir(parents=True, exist_ok=True)
    existing = table.schema.metadata or {}
    table = table.replace_schema_metadata({**existing, META_KEY: json.dumps(meta).encode()})
    tmp = path.with_suffix(path.suffix + ".tmp")
    pq.write_table(table, tmp, compression="zstd")
    os.replace(tmp, path)


def read_meta(path: Path) -> dict[str, Any] | None:
    """Provenance of a stored file, or ``None`` if it is missing or unreadable."""
    try:
        raw = (pq.read_schema(path).metadata or {}).get(META_KEY)
    except (OSError, pa.ArrowInvalid):
        return None
    return json.loads(raw) if raw else None
