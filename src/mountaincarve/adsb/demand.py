"""Arrival demand from raw state vectors: entry point/time, runway, landing time.

Per UTC day, the hourly state files of that day (plus a lookback into the previous
day) are scanned for arrivals with plain geometry, no external flight catalog:

1. Ground rows (if any) are dropped and each aircraft's airborne track is split into
   segments at gaps longer than ``gap_s``.
2. A point is *on final* for a runway end if it lies up to ``final_len_m`` before the
   threshold, within ``xtrack_max_m`` of the extended centerline, heads within
   ``heading_tol_deg`` of the runway course, and is below ``final_ceiling_ft`` above
   field elevation. Each point takes the runway end with the smallest cross-track.
3. Consecutive on-final points of a segment form an approach *pass*; a pass needs
   ``min_final_points`` points spanning ``min_final_span_m`` along track. A pass
   followed by another within ``go_around_s`` is a go-around; the last one lands.
4. Landing time is the threshold crossing (``along = 0``) from a line fit of time
   against along-track distance on the last 8 km of the pass.
5. Entry is the last inbound crossing of the ``entry_radius_nm`` circle around the
   aerodrome reference point before landing, linearly interpolated. A track that is
   already inside the circle when first seen gets its first point and
   ``entry_observed = False`` (report those separately; they are partial tracks).

The runway is the one actually used, which is what the demand needs as the
requested runway.
"""

from __future__ import annotations

import datetime as dt
import logging
import math
from dataclasses import asdict, dataclass

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from mountaincarve.adsb.airports import EARTH_RADIUS_M, FT_PER_M, M_PER_NM, Airport
from mountaincarve.adsb.store import AdsbStore, read_meta, write_table
from mountaincarve.adsb.timewindow import DAY_S, HOUR_S, UTC, day_start, iso_hour

log = logging.getLogger(__name__)

MS_TO_KT = 3_600.0 / M_PER_NM

DEMAND_SCHEMA = pa.schema(
    [
        ("flight_id", pa.string()),
        ("icao24", pa.string()),
        ("callsign", pa.string()),
        ("runway", pa.string()),
        ("landing_time", pa.int64()),
        ("landing_time_utc", pa.timestamp("s", tz="UTC")),
        ("entry_time", pa.int64()),
        ("entry_time_utc", pa.timestamp("s", tz="UTC")),
        ("entry_lat", pa.float64()),
        ("entry_lon", pa.float64()),
        ("entry_alt_ft", pa.float64()),
        ("entry_bearing_deg", pa.float64()),
        ("entry_dist_nm", pa.float64()),
        ("entry_gs_kt", pa.float64()),
        ("entry_observed", pa.bool_()),
        ("transit_s", pa.int64()),
        ("n_go_arounds", pa.int32()),
        ("final_xtrack_m", pa.float64()),
    ]
)


@dataclass(frozen=True)
class DemandParams:
    entry_radius_nm: float = 50.0
    lookback_h: int = 2
    gap_s: int = 600
    final_len_m: float = 15_000.0
    xtrack_max_m: float = 300.0
    heading_tol_deg: float = 20.0
    final_ceiling_ft: float = 4_500.0
    min_final_points: int = 4
    min_final_span_m: float = 2_000.0
    pass_gap_s: int = 120
    go_around_s: int = 1_800


# --------------------------------------------------------------------------- loading


def load_states(store: AdsbStore, hours: list[int]) -> tuple[pd.DataFrame, list[int]]:
    """Concatenate the hourly state files that exist. Returns ``(frame, hours_found)``."""
    frames, found = [], []
    for hour in hours:
        path = store.states_path(hour)
        if path.exists():
            frames.append(pq.read_table(path).to_pandas())
            found.append(hour)
    if not frames:
        return pd.DataFrame(), found
    return pd.concat(frames, ignore_index=True), found


# --------------------------------------------------------------------------- geometry


def _enu(lat: np.ndarray, lon: np.ndarray, lat0: float, lon0: float) -> tuple[np.ndarray, ...]:
    """Local east/north metres around ``(lat0, lon0)`` (equirectangular; fine at TMA scale)."""
    x = EARTH_RADIUS_M * math.cos(math.radians(lat0)) * np.radians(lon - lon0)
    y = EARTH_RADIUS_M * np.radians(lat - lat0)
    return x, y


def _assign_final_runway(
    df: pd.DataFrame, airport: Airport, p: DemandParams
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Per point: index of the runway end it is on final for (-1 if none), along, |xtrack|."""
    n = len(df)
    best = np.full(n, -1, dtype=np.int64)
    best_c = np.full(n, np.inf)
    best_a = np.full(n, np.nan)
    lat, lon = df["lat"].to_numpy(float), df["lon"].to_numpy(float)
    hdg = df["heading"].to_numpy(float)
    alt_m = df["baroaltitude"].to_numpy(float)
    alt_m = np.where(np.isfinite(alt_m), alt_m, df["geoaltitude"].to_numpy(float))
    low = ~(alt_m * FT_PER_M > airport.elevation_ft + p.final_ceiling_ft)  # NaN altitude passes
    for k, rwy in enumerate(airport.runways):
        x, y = _enu(lat, lon, rwy.lat, rwy.lon)
        ux, uy = math.sin(math.radians(rwy.heading_deg)), math.cos(math.radians(rwy.heading_deg))
        along = x * ux + y * uy
        cross = np.abs(-x * uy + y * ux)
        herr = np.abs((hdg - rwy.heading_deg + 180.0) % 360.0 - 180.0)
        ok = (
            low
            & (along >= -p.final_len_m)
            & (along <= 500.0)
            & (cross <= p.xtrack_max_m)
            & (herr <= p.heading_tol_deg)
            & (cross < best_c)
        )
        best[ok], best_c[ok], best_a[ok] = k, cross[ok], along[ok]
    return best, best_a, best_c


# --------------------------------------------------------------------------- extraction


@dataclass
class _Pass:
    runway: int
    rows: np.ndarray  # positional indices into the frame
    t_first: int
    t_last: int


def _passes(seg_rows: np.ndarray, t: np.ndarray, rwy: np.ndarray, along: np.ndarray,
            p: DemandParams) -> list[_Pass]:
    fin = seg_rows[rwy[seg_rows] >= 0]
    if len(fin) == 0:
        return []
    breaks = np.flatnonzero(np.diff(t[fin]) > p.pass_gap_s) + 1
    chunks: list[tuple[int, np.ndarray]] = []
    for chunk in np.split(fin, breaks):
        ids, counts = np.unique(rwy[chunk], return_counts=True)
        k = int(ids[np.argmax(counts)])
        rows = chunk[rwy[chunk] == k]
        prev = chunks[-1] if chunks else None
        # A coverage dropout on the same final splits it in two; the second part then
        # starts no further back than the first ended. A go-around restarts far back.
        if prev and prev[0] == k and along[rows[0]] >= along[prev[1][-1]] - 500.0:
            chunks[-1] = (k, np.concatenate([prev[1], rows]))
        else:
            chunks.append((k, rows))
    out = []
    for k, rows in chunks:
        a = along[rows]
        if len(rows) < p.min_final_points or np.ptp(a) < p.min_final_span_m:
            continue
        if np.polyfit(t[rows] - t[rows[0]], a, 1)[0] <= 0:  # must move toward the threshold
            continue
        out.append(_Pass(k, rows, int(t[rows[0]]), int(t[rows[-1]])))
    return out


def _landing_time(rows: np.ndarray, t: np.ndarray, along: np.ndarray) -> int:
    near = rows[along[rows] >= -8_000.0]
    if len(near) < 2:
        near = rows
    a, tt = along[near], t[near].astype(float)
    if len(near) >= 2 and np.ptp(a) > 0:
        slope, intercept = np.polyfit(a, tt - tt[0], 1)
        if slope > 0:
            return int(round(tt[0] + intercept))
    return int(tt[np.argmin(np.abs(a))])


def _entry(seg_rows: np.ndarray, landing_t: int, cols: dict[str, np.ndarray],
           airport: Airport, radius_m: float) -> dict[str, float | int | bool]:
    rows = seg_rows[cols["time"][seg_rows] <= landing_t]
    r = cols["r"][rows]
    crossing = np.flatnonzero((r[:-1] > radius_m) & (r[1:] <= radius_m))
    if len(crossing):
        i0, i1 = rows[crossing[-1]], rows[crossing[-1] + 1]
        f = (cols["r"][i0] - radius_m) / (cols["r"][i0] - cols["r"][i1])
        observed = True
    else:
        i0 = i1 = rows[0]
        f = 0.0
        observed = False

    def lerp(name: str) -> float:
        v0, v1 = cols[name][i0], cols[name][i1]
        if not np.isfinite(v0):
            return float(v1)
        if not np.isfinite(v1):
            return float(v0)
        return float(v0 + f * (v1 - v0))

    lat, lon = lerp("lat"), lerp("lon")
    x, y = _enu(np.array([lat]), np.array([lon]), airport.lat, airport.lon)
    return {
        "entry_time": int(round(lerp("time"))),
        "entry_lat": lat,
        "entry_lon": lon,
        "entry_alt_ft": lerp("alt_m") * FT_PER_M,
        "entry_bearing_deg": float(np.degrees(np.arctan2(x[0], y[0])) % 360.0),
        "entry_dist_nm": float(math.hypot(x[0], y[0]) / M_PER_NM),
        "entry_gs_kt": lerp("velocity") * MS_TO_KT,
        "entry_observed": observed,
    }


def extract_arrivals(df: pd.DataFrame, airport: Airport, p: DemandParams) -> pd.DataFrame:
    """Arrival rows (``DEMAND_SCHEMA`` columns) from a frame of raw state vectors."""
    if df.empty:
        return pd.DataFrame(columns=DEMAND_SCHEMA.names)
    keep = df["lat"].notna() & df["lon"].notna()
    if "onground" in df:  # current downloads are airborne-only and have no such column
        keep &= df["onground"] != True  # noqa: E712
    df = df.loc[keep]
    df = df.sort_values(["icao24", "time"], kind="stable").reset_index(drop=True)
    if df.empty:
        return pd.DataFrame(columns=DEMAND_SCHEMA.names)

    t = df["time"].to_numpy(np.int64)
    ac = df["icao24"].to_numpy()
    new_seg = np.r_[True, (ac[1:] != ac[:-1]) | (np.diff(t) > p.gap_s)]
    seg_id = np.cumsum(new_seg) - 1
    seg_bounds = np.r_[np.flatnonzero(new_seg), len(df)]

    rwy, along, cross = _assign_final_runway(df, airport, p)
    x, y = _enu(df["lat"].to_numpy(float), df["lon"].to_numpy(float), airport.lat, airport.lon)
    alt_m = df["baroaltitude"].to_numpy(float)
    cols = {
        "time": t.astype(float),
        "lat": df["lat"].to_numpy(float),
        "lon": df["lon"].to_numpy(float),
        "alt_m": np.where(np.isfinite(alt_m), alt_m, df["geoaltitude"].to_numpy(float)),
        "velocity": df["velocity"].to_numpy(float),
        "r": np.hypot(x, y),
    }
    callsigns = df["callsign"].fillna("").to_numpy()
    radius_m = p.entry_radius_nm * M_PER_NM

    records = []
    for s in np.unique(seg_id[rwy >= 0]):
        seg_rows = np.arange(seg_bounds[s], seg_bounds[s + 1])
        passes = _passes(seg_rows, t, rwy, along, p)
        go_arounds = 0
        for i, ps in enumerate(passes):
            if i + 1 < len(passes) and passes[i + 1].t_first - ps.t_last <= p.go_around_s:
                go_arounds += 1
                continue
            landing_t = _landing_time(ps.rows, t, along)
            rec = _entry(seg_rows, landing_t, cols, airport, radius_m)
            names = [c for c in callsigns[seg_rows] if c]
            callsign = max(set(names), key=names.count) if names else ""
            icao24 = str(ac[seg_rows[0]])
            records.append(
                {
                    "flight_id": f"{icao24}-{landing_t}",
                    "icao24": icao24,
                    "callsign": callsign,
                    "runway": airport.runways[ps.runway].ident,
                    "landing_time": landing_t,
                    **rec,
                    "transit_s": landing_t - rec["entry_time"],
                    "n_go_arounds": go_arounds,
                    "final_xtrack_m": float(np.median(cross[ps.rows])),
                }
            )
            go_arounds = 0
    out = pd.DataFrame.from_records(records, columns=[
        n for n in DEMAND_SCHEMA.names if not n.endswith("_utc")
    ])
    out["landing_time_utc"] = pd.to_datetime(out["landing_time"], unit="s", utc=True)
    out["entry_time_utc"] = pd.to_datetime(out["entry_time"], unit="s", utc=True)
    out = out[DEMAND_SCHEMA.names].sort_values("landing_time", kind="stable")
    return out.reset_index(drop=True)


# --------------------------------------------------------------------------- per-day driver


def compute_demand_day(
    store: AdsbStore, airport: Airport, day: dt.date, p: DemandParams
) -> tuple[pd.DataFrame, dict] | None:
    """Compute and write ``demand/<day>.parquet``. ``None`` if no state hour of that day exists."""
    d0 = day_start(day)
    day_hours = list(range(d0, d0 + DAY_S, HOUR_S))
    lookback = list(range(d0 - p.lookback_h * HOUR_S, d0, HOUR_S))
    frame, found = load_states(store, lookback + day_hours)
    found_day = [h for h in found if h >= d0]
    if not found_day:
        return None
    arrivals = extract_arrivals(frame, airport, p)
    arrivals = arrivals.loc[
        (arrivals["landing_time"] >= d0) & (arrivals["landing_time"] < d0 + DAY_S)
    ].reset_index(drop=True)
    missing = [iso_hour(h) for h in lookback + day_hours if h not in found]
    meta = {
        "kind": "demand",
        "icao": airport.icao,
        "day_utc": day.isoformat(),
        "params": asdict(p),
        "arrivals": len(arrivals),
        "entry_unobserved": int((~arrivals["entry_observed"]).sum()),
        "hours_used": [iso_hour(h) for h in found],
        "hours_missing": missing,
        "computed_at": dt.datetime.now(UTC).isoformat(timespec="seconds"),
    }
    table = pa.Table.from_pandas(arrivals, schema=DEMAND_SCHEMA, preserve_index=False)
    write_table(store.demand_path(day), table, meta)
    return arrivals, meta


def load_demand(store: AdsbStore, t0: dt.datetime, t1: dt.datetime) -> pd.DataFrame:
    """Stored demand rows with ``landing_time`` in ``[t0, t1)``."""
    from mountaincarve.adsb.timewindow import utc_days

    frames = []
    for day in utc_days(t0, t1):
        path = store.demand_path(day)
        if path.exists():
            frames.append(pq.read_table(path).to_pandas())
    if not frames:
        return pd.DataFrame(columns=DEMAND_SCHEMA.names)
    df = pd.concat(frames, ignore_index=True)
    lo, hi = int(t0.timestamp()), int(t1.timestamp())
    return df.loc[(df["landing_time"] >= lo) & (df["landing_time"] < hi)].reset_index(drop=True)


def demand_meta(store: AdsbStore, day: dt.date) -> dict | None:
    return read_meta(store.demand_path(day))
