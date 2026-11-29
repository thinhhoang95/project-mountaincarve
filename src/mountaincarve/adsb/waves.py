"""Build TMA environments and arrival waves from stored ADS-B demand (plan §6 M0/M1).

Loads ``data/adsb/<ICAO>/demand/*.parquet``, transforms observed arrivals into a
runway's FAF frame, clusters entry bearings into named entry streams (e.g. KDFW
18R's NW and SW corner posts), and slices real traffic into nominal, burst, and
calibration ``ArrivalWave`` instances.
"""

from __future__ import annotations

import hashlib
import math
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow.parquet as pq

from mountaincarve.adsb.airports import Airport, KDFW
from mountaincarve.env import (
    ArrivalFlight,
    ArrivalWave,
    FafGate,
    KeepOutZone,
    OpsCostWeights,
    TmaEnvironment,
    WakeClass,
    WindSpec,
)
from mountaincarve.frame import FafFrame
from mountaincarve.grid import Grid3D


def _isa_sqrt_sigma(alt_ft: float) -> float:
    """Approximate sqrt(rho / rho_0) in the troposphere for GS->CAS conversion."""
    alt_m = max(0.0, min(alt_ft * 0.3048, 11_000.0))
    t_ratio = 1.0 - 0.0065 * alt_m / 288.15
    sigma = t_ratio ** 4.2561
    return math.sqrt(max(sigma, 0.1))


def _assign_stream(bearing_deg: float) -> str:
    """Map aerodrome entry bearing (deg) to quadrant corner-post stream name."""
    b = bearing_deg % 360.0
    if 0.0 <= b < 90.0:
        return "NE"
    if 90.0 <= b < 180.0:
        return "SE"
    if 180.0 <= b < 270.0:
        return "SW"
    return "NW"


def _deterministic_wake(icao24: str) -> WakeClass:
    """Deterministic wake mix (~75% M, ~15% H, ~10% L) keyed on icao24."""
    h = int(hashlib.blake2b(icao24.encode("ascii", errors="ignore"), digest_size=2).hexdigest(), 16)
    r = (h % 100) / 100.0
    if r < 0.10:
        return "L"
    if r < 0.85:
        return "M"
    return "H"


def load_all_demand(demand_dir: Path) -> pd.DataFrame:
    """Read and concatenate all ``*.parquet`` files in ``demand_dir``."""
    files = sorted(demand_dir.glob("*.parquet"))
    if not files:
        raise FileNotFoundError(f"No demand parquet files found in {demand_dir}")
    frames = [pq.read_table(f).to_pandas() for f in files]
    df = pd.concat(frames, ignore_index=True)
    return df.sort_values("entry_time", kind="stable").reset_index(drop=True)


def make_kdfw_18r_env(
    *,
    cell_nm: float = 2.0,
    x_shift_nm: float = 0.0,
    y_shift_nm: float = 0.0,
    include_keepouts: bool = True,
    cost_weights: OpsCostWeights | None = None,
) -> TmaEnvironment:
    """Create the KDFW Runway 18R two-stream TMA environment in the FAF frame.

    Runway 18R heads ~176 deg (south):
    - ``+x`` points south (toward threshold), ``-x`` points north (extended final).
    - ``+y`` points east (left of 18R), ``-y`` points west (right of 18R).
    - NW corner post sits around ``x ~ -40 NM, y ~ -30 NM``;
      SW corner post sits around ``x ~ +20..+30 NM, y ~ -40 NM``.
    - Departure keep-out zones sit east of the airport (parallel runways 17C/17L
      and east departure corridor, ``y > +6 NM``) and immediately south of the
      FAF (runway/departure climb corridor ``x > +3 NM, |y| < 6 NM``).
    """
    frame = FafFrame.from_airport(KDFW, "18R", faf_dist_nm=5.0)
    # Grid covering x in [-60, +40] NM, y in [-60, +20] NM, altitude bands 2,000 ft
    x0 = -60.0 + x_shift_nm
    y0 = -60.0 + y_shift_nm
    nx = int(round(100.0 / cell_nm))
    ny = int(round(80.0 / cell_nm))
    z_edges = (1_000.0, 3_000.0, 5_000.0, 7_000.0, 9_000.0, 11_000.0, 13_000.0, 15_000.0, 19_000.0, 25_000.0)
    grid = Grid3D(x0=x0, y0=y0, cell_nm=cell_nm, nx=nx, ny=ny, z_edges=z_edges)

    keep_outs: tuple[KeepOutZone, ...] = ()
    if include_keepouts:
        keep_outs = (
            KeepOutZone(
                name="east_parallel_departures",
                polygon_nm=((15.0, 7.0), (15.0, 35.0), (-35.0, 35.0), (-35.0, 7.0)),
                z_min_ft=0.0,
                z_max_ft=18_000.0,
            ),
            KeepOutZone(
                name="south_departure_climb",
                polygon_nm=((3.5, -5.0), (3.5, 7.0), (22.0, 7.0), (22.0, -5.0)),
                z_min_ft=0.0,
                z_max_ft=12_000.0,
            ),
        )

    return TmaEnvironment(
        name="KDFW_18R_two_stream",
        frame=frame,
        grid=grid,
        faf_gate=FafGate(
            alt_min_ft=2_400.0,
            alt_max_ft=3_800.0,
            cas_min_kt=150.0,
            cas_max_kt=210.0,
            min_stabilized_nm=4.0,
        ),
        keep_outs=keep_outs,
        cost_weights=cost_weights or OpsCostWeights(),
    )


def build_waves_from_adsb(
    demand_df: pd.DataFrame,
    airport: Airport,
    runway: str,
    frame: FafFrame,
    *,
    allowed_streams: tuple[str, ...] = ("NW", "SW"),
    min_flights: int = 5,
    max_flights: int = 10,
    window_s: int = 900,
    max_waves: int = 30,
    entry_radius_scale_nm: float | None = 38.0,
    wind: WindSpec | None = None,
) -> list[ArrivalWave]:
    """Slice real ADS-B demand for ``runway`` into non-overlapping arrival waves.

    Parameters
    ----------
    allowed_streams:
        Filter to specific entry quadrants (default ``("NW", "SW")`` for KDFW 18R
        two-stream benchmark).
    entry_radius_scale_nm:
        If set, radially projects entry coordinates onto this distance from the
        FAF (keeps real entry bearings, timing, and relative geometry while
        keeping TMA rollout lengths uniform and fast). Pass ``None`` to keep raw
        50 NM ADS-B boundary coordinates.
    """
    sub = demand_df.loc[
        (demand_df["runway"] == runway) & (demand_df["entry_observed"] == True)  # noqa: E712
    ].copy()
    if sub.empty:
        return []
    sub["stream"] = sub["entry_bearing_deg"].map(_assign_stream)
    sub = sub.loc[sub["stream"].isin(allowed_streams)].sort_values("entry_time", kind="stable")
    if sub.empty:
        return []

    xs, ys = frame.to_faf_many(sub["entry_lat"].to_numpy(float), sub["entry_lon"].to_numpy(float))
    sub = sub.reset_index(drop=True)
    sub["x_nm"] = xs
    sub["y_nm"] = ys

    # Slide non-overlapping windows of length window_s
    t_all = sub["entry_time"].to_numpy(np.int64)
    waves: list[ArrivalWave] = []
    idx = 0
    n = len(sub)
    while idx < n and len(waves) < max_waves:
        t0 = int(t_all[idx])
        end = idx
        while end < n and (t_all[end] - t0) <= window_s and (end - idx) < max_flights:
            end += 1
        chunk = sub.iloc[idx:end]
        if len(chunk) >= min_flights:
            flights: list[ArrivalFlight] = []
            for row in chunk.itertuples(index=False):
                x_nm = float(row.x_nm)
                y_nm = float(row.y_nm)
                if entry_radius_scale_nm is not None:
                    r = math.hypot(x_nm, y_nm)
                    if r > 1.0:
                        scale = entry_radius_scale_nm / r
                        x_nm *= scale
                        y_nm *= scale
                raw_alt = float(row.entry_alt_ft) if np.isfinite(row.entry_alt_ft) else 12_000.0
                alt_ft = float(np.clip(raw_alt, 9_000.0, 15_000.0))
                raw_gs = float(row.entry_gs_kt) if np.isfinite(row.entry_gs_kt) else 320.0
                cas_kt = float(np.clip(raw_gs * _isa_sqrt_sigma(alt_ft), 220.0, 275.0))
                flights.append(
                    ArrivalFlight(
                        flight_id=str(row.flight_id),
                        entry_fix=str(row.stream),
                        entry_time_s=float(row.entry_time - t0),
                        entry_x_nm=x_nm,
                        entry_y_nm=y_nm,
                        entry_alt_ft=alt_ft,
                        entry_cas_kt=cas_kt,
                        wake=_deterministic_wake(str(row.icao24)),
                        aircraft_type="synthetic",
                    )
                )
            # Classify burst vs nominal by mean inter-arrival gap
            span = max(1.0, flights[-1].entry_time_s - flights[0].entry_time_s)
            mean_gap = span / max(1, len(flights) - 1)
            kind = "burst" if mean_gap < 95.0 else "nominal"
            waves.append(
                ArrivalWave(
                    wave_id=f"{airport.icao}_{runway}_w{len(waves):03d}_{kind}",
                    flights=tuple(flights),
                    wind=wind or WindSpec(from_deg=200.0, speed_kt=12.0),
                    kind=kind,
                    source_meta={
                        "airport": airport.icao,
                        "runway": runway,
                        "t0_unix": t0,
                        "n_flights": len(flights),
                        "mean_gap_s": round(mean_gap, 1),
                    },
                )
            )
            idx = end
        else:
            idx += 1
    return waves


def select_benchmark_waves(
    waves: list[ArrivalWave],
    *,
    n_nominal: int = 3,
    n_burst: int = 3,
    compress_burst_factor: float = 0.72,
) -> list[ArrivalWave]:
    """Select a balanced set of nominal and high-pressure burst waves.

    Real KDFW 18R arrivals already have ATC metering applied before the 50 NM
    ring, so natural entry gaps are often ~90-120 s. When ``compress_burst_factor``
    < 1.0, the densest waves have their relative entry timestamps compressed to
    create guaranteed delay-absorption pressure (plan §6 M0 check).
    """
    by_gap = sorted(waves, key=lambda w: float(w.source_meta.get("mean_gap_s", 120.0)))
    chosen: list[ArrivalWave] = []

    # Densest -> burst waves (optionally compressed to guarantee delay pressure)
    for k, w in enumerate(by_gap[:n_burst]):
        if compress_burst_factor < 1.0:
            flights = tuple(
                ArrivalFlight(
                    flight_id=f.flight_id,
                    entry_fix=f.entry_fix,
                    entry_time_s=round(f.entry_time_s * compress_burst_factor, 1),
                    entry_x_nm=f.entry_x_nm,
                    entry_y_nm=f.entry_y_nm,
                    entry_alt_ft=f.entry_alt_ft,
                    entry_cas_kt=f.entry_cas_kt,
                    wake=f.wake,
                    aircraft_type=f.aircraft_type,
                    entry_heading_deg=f.entry_heading_deg,
                )
                for f in w.flights
            )
            span = max(1.0, flights[-1].entry_time_s - flights[0].entry_time_s)
            mean_gap = span / max(1, len(flights) - 1)
            meta = dict(w.source_meta)
            meta["mean_gap_s"] = round(mean_gap, 1)
            meta["compressed_by"] = compress_burst_factor
            chosen.append(
                ArrivalWave(
                    wave_id=f"burst_{k:02d}_{w.wave_id}",
                    flights=flights,
                    wind=w.wind,
                    kind="burst",
                    source_meta=meta,
                )
            )
        else:
            chosen.append(w)

    # Well-spaced -> nominal waves
    nominal_pool = [w for w in by_gap[n_burst:] if len(w.flights) >= 5]
    step = max(1, len(nominal_pool) // max(1, n_nominal))
    for k, w in enumerate(nominal_pool[::step][:n_nominal]):
        chosen.append(
            ArrivalWave(
                wave_id=f"nominal_{k:02d}_{w.wave_id}",
                flights=w.flights,
                wind=w.wind,
                kind="nominal",
                source_meta=dict(w.source_meta),
            )
        )
    return chosen
