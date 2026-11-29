from __future__ import annotations

import datetime as dt
import math
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from mountaincarve.adsb.airports import EARTH_RADIUS_M, FT_PER_M, KDFW, M_PER_NM, bearing_deg
from mountaincarve.adsb.demand import DemandParams, compute_demand_day, extract_arrivals
from mountaincarve.adsb.states import (
    STATES_SCHEMA,
    StatesRequest,
    build_states_query,
    download_states,
)
from mountaincarve.adsb.store import AdsbStore, read_meta, write_table
from mountaincarve.adsb.timewindow import resolve_window, utc_days, utc_hours

# Optional suite: deselected by default (see pyproject addopts); run with `uv run pytest -m adsb`.
pytestmark = pytest.mark.adsb

CHI = ZoneInfo("America/Chicago")
T0 = int(dt.datetime(2026, 4, 1, 15, tzinfo=dt.UTC).timestamp())

# ------------------------------------------------------------------ time windows


def test_default_window_is_one_local_day():
    t0, t1 = resolve_window("2026-04-01", None, CHI)
    assert t0 == dt.datetime(2026, 4, 1, 5, tzinfo=dt.UTC)  # CDT = UTC-5
    assert len(utc_hours(t0, t1)) == 24
    assert utc_days(t0, t1) == [dt.date(2026, 4, 1), dt.date(2026, 4, 2)]


def test_dst_day_has_23_hours():
    t0, t1 = resolve_window("2026-03-08", None, CHI)
    assert (t1 - t0) == dt.timedelta(hours=23)


def test_explicit_offset_and_bad_order():
    t0, _ = resolve_window("2026-04-01T12:00+00:00", "2026-04-01T13:00+00:00", CHI)
    assert t0.hour == 12
    with pytest.raises(ValueError):
        resolve_window("2026-04-02", "2026-04-01", CHI)


# ------------------------------------------------------------------ states download


def test_query_is_simple_filtered_scan():
    req = StatesRequest.around(KDFW, 80.0, sample_s=5)
    sql = build_states_query(T0, req)
    assert f"hour = {T0}" in sql
    assert f"lat BETWEEN {req.lat_min} AND {req.lat_max}" in sql
    assert "time % 5 = 0" in sql
    assert "time - lastcontact <= 15" in sql and "onground = false" in sql
    assert "coalesce(baroaltitude, geoaltitude, 0) <= 9144" in sql  # 30,000 ft default
    # OpenSky guide: no windows, joins or server-side sorting
    for heavy in ("OVER", "JOIN", "ORDER BY", "GROUP BY"):
        assert heavy not in sql.upper()
    loose = build_states_query(T0, StatesRequest.around(KDFW, 80.0, sample_s=1, ceiling_ft=0))
    assert "time %" not in loose and "coalesce" not in loose
    assert req.lat_max - KDFW.lat == pytest.approx(80 / 60, abs=1e-3)


class FakeRunner:
    def __init__(self, fail_hours=()):
        self.calls: list[str] = []
        self.fail_hours = set(fail_hours)

    def run(self, sql):
        self.calls.append(sql)
        hour = int(sql.split("hour = ")[1].split()[0])
        if hour in self.fail_hours:
            raise RuntimeError("boom")
        cols = list(reversed(STATES_SCHEMA.names))  # column order must not matter
        rows = [
            {"time": hour + t, "icao24": icao, "callsign": cs, "lat": 33.0, "lon": -97.0,
             "baroaltitude": 1000.0, "geoaltitude": 1010.0, "velocity": 100.0, "heading": 180.0}
            for t, icao, cs in (
                (20, "abc123", "AAL1  "), (10, "abc123", "AAL1"), (10, "000aaa", "  ")
            )
        ]
        if hour == T0 + 3600:
            return cols, []
        return cols, [tuple(r[c] for c in cols) for r in rows]


def test_download_skips_current_and_redownloads_on_param_change(tmp_path):
    store = AdsbStore(tmp_path, "KDFW")
    hours = [T0, T0 + 3600, T0 + 7200]
    req = StatesRequest.around(KDFW, 80.0)
    runner = FakeRunner(fail_hours={T0 + 7200})

    counts = download_states(runner, store, hours, req)
    assert counts == {"downloaded": 2, "skipped": 0, "failed": 1, "rows": 3}
    table = pq.read_table(store.states_path(T0))
    assert table.schema.equals(STATES_SCHEMA, check_metadata=False)
    # sorted locally by (icao24, time); blank callsigns become null
    assert table.column("icao24").to_pylist() == ["000aaa", "abc123", "abc123"]
    assert table.column("time").to_pylist() == [T0 + 10, T0 + 10, T0 + 20]
    assert table.column("callsign").to_pylist() == [None, "AAL1", "AAL1"]
    assert pq.read_table(store.states_path(T0 + 3600)).num_rows == 0  # empty hour is kept
    assert not store.states_path(T0 + 7200).exists()
    assert read_meta(store.states_path(T0))["request"]["sample_s"] == 10

    runner.fail_hours.clear()
    counts = download_states(runner, store, hours, req)
    assert counts["skipped"] == 2 and counts["downloaded"] == 1

    counts = download_states(runner, store, hours, StatesRequest.around(KDFW, 100.0))
    assert counts["downloaded"] == 3


# ------------------------------------------------------------------ demand extraction

STEP_S = 5


def _to_latlon(x, y, ref_lat, ref_lon):
    lat = ref_lat + np.degrees(np.asarray(y) / EARTH_RADIUS_M)
    lon = ref_lon + np.degrees(np.asarray(x) / (EARTH_RADIUS_M * math.cos(math.radians(ref_lat))))
    return lat, lon


def _leg(rwy, along0, along1, speed_ms, offset_m=0.0, alt_ft=None):
    """Straight leg parallel to ``rwy``'s centerline (relative to its threshold)."""
    n = max(2, int(abs(along1 - along0) / (speed_ms * STEP_S)))
    a = np.linspace(along0, along1, n)
    h = math.radians(rwy.heading_deg)
    ux, uy = math.sin(h), math.cos(h)
    x, y = a * ux + offset_m * uy, a * uy - offset_m * ux
    lat, lon = _to_latlon(x, y, rwy.lat, rwy.lon)
    hdg = (rwy.heading_deg if along1 > along0 else rwy.heading_deg + 180.0) % 360.0
    if callable(alt_ft):
        alt_ft = alt_ft(a)
    elif alt_ft is None:  # 3-degree glide to the threshold, capped
        alt_ft = np.minimum(KDFW.elevation_ft + np.maximum(-a, 0) * math.tan(math.radians(3))
                            * FT_PER_M, 11_000.0)
    alt_m = np.broadcast_to(np.asarray(alt_ft, float) / FT_PER_M, a.shape)
    return lat, lon, np.full(n, hdg), alt_m


def _track(icao, legs, t_start, speed_ms):
    lat, lon, hdg, alt = (np.concatenate(v) for v in zip(*legs, strict=True))
    t = t_start + STEP_S * np.arange(len(lat))
    return pd.DataFrame({
        "time": t, "icao24": icao, "callsign": f"T{icao}", "lat": lat, "lon": lon,
        "baroaltitude": alt, "geoaltitude": alt, "velocity": speed_ms, "heading": hdg,
        "vertrate": 0.0, "onground": False, "squawk": None, "lastposupdate": t - 1.0,
    })


def test_straight_in_arrival_picks_runway_entry_and_landing_time():
    rwy = KDFW.runway("17C")
    v = 80.0
    df = _track("a1", [_leg(rwy, -70 * M_PER_NM, 0.0, v)], T0, v)
    out = extract_arrivals(df, KDFW, DemandParams())
    assert len(out) == 1
    row = out.iloc[0]
    assert row.runway == "17C"  # 17R is only ~365 m to the west
    assert abs(row.landing_time - df["time"].iloc[-1]) <= STEP_S
    assert row.entry_observed
    assert row.entry_dist_nm == pytest.approx(50.0, abs=0.05)
    expected_bearing = bearing_deg(KDFW.lat, KDFW.lon, row.entry_lat, row.entry_lon)
    assert row.entry_bearing_deg == pytest.approx(expected_bearing, abs=0.5)
    assert row.entry_bearing_deg == pytest.approx(0.0, abs=2.0) or row.entry_bearing_deg > 358
    assert row.transit_s == row.landing_time - row.entry_time
    assert row.final_xtrack_m < 30
    assert row.n_go_arounds == 0
    assert row.landing_time_utc == pd.Timestamp(row.landing_time, unit="s", tz="UTC")


def test_go_around_counts_once_and_lands_on_second_pass():
    rwy = KDFW.runway("17C")
    v = 80.0
    legs = [
        _leg(rwy, -70 * M_PER_NM, 1_000.0, v),            # first approach, goes around
        _leg(rwy, 1_000.0, 8_000.0, v, alt_ft=2_600.0),   # climb out past the runway
        _leg(rwy, 8_000.0, -20_000.0, v, offset_m=5_000.0, alt_ft=3_000.0),  # downwind
        _leg(rwy, -20_000.0, 0.0, v),                     # second approach, lands
    ]
    df = _track("a2", legs, T0, v)
    out = extract_arrivals(df, KDFW, DemandParams())
    assert len(out) == 1
    assert out.iloc[0].n_go_arounds == 1
    assert abs(out.iloc[0].landing_time - df["time"].iloc[-1]) <= STEP_S
    assert out.iloc[0].entry_observed


def test_departure_and_ground_rows_are_not_arrivals():
    rwy = KDFW.runway("17R")
    v = 90.0
    dep = _track("d1", [_leg(rwy, 0.0, 40_000.0, v, alt_ft=lambda a: 700.0 + 0.25 * a)], T0, v)
    taxi = _track("g1", [_leg(rwy, -3_000.0, 0.0, 10.0)], T0, 10.0)
    taxi["onground"] = True
    out = extract_arrivals(pd.concat([dep, taxi], ignore_index=True), KDFW, DemandParams())
    assert out.empty


def test_track_first_seen_inside_entry_circle_is_flagged():
    rwy = KDFW.runway("35L")
    v = 75.0
    df = _track("a3", [_leg(rwy, -20 * M_PER_NM, 0.0, v)], T0, v)
    out = extract_arrivals(df, KDFW, DemandParams())
    assert len(out) == 1 and out.iloc[0].runway == "35L"
    assert not out.iloc[0].entry_observed
    assert out.iloc[0].entry_dist_nm < 50


def test_compute_demand_day_uses_lookback_and_filters_to_day(tmp_path):
    store = AdsbStore(tmp_path, "KDFW")
    rwy = KDFW.runway("13R")
    v = 80.0
    day = dt.date(2026, 4, 2)
    midnight = int(dt.datetime(2026, 4, 2, tzinfo=dt.UTC).timestamp())
    # ~1,390 s flight: lands ~10 min after midnight, entered the circle the previous UTC day.
    df = _track("a4", [_leg(rwy, -60 * M_PER_NM, 0.0, v)], midnight - 800, v)
    df["time"] = df["time"].astype("int64")
    for hour, chunk in df.groupby(df["time"] // 3600 * 3600):
        table = pa.Table.from_pandas(chunk[STATES_SCHEMA.names], schema=STATES_SCHEMA,
                                     preserve_index=False)
        write_table(store.states_path(int(hour)), table, {"kind": "states"})

    arrivals, meta = compute_demand_day(store, KDFW, day, DemandParams())
    assert len(arrivals) == 1 and arrivals.iloc[0].runway == "13R"
    assert arrivals.iloc[0].entry_time < midnight <= arrivals.iloc[0].landing_time
    assert meta["arrivals"] == 1 and len(meta["hours_missing"]) == 24 + 2 - 2
    stored = pq.read_table(store.demand_path(day)).to_pandas()
    assert stored["flight_id"].tolist() == arrivals["flight_id"].tolist()
    assert compute_demand_day(store, KDFW, dt.date(2026, 4, 5), DemandParams()) is None


# ------------------------------------------------------------------ credentials discovery


@pytest.fixture
def isolated_creds(tmp_path, monkeypatch):
    """No env credentials, cwd = tmp_path, and no repo-root opensky.conf."""
    from mountaincarve.adsb import opensky

    for var in ("OPENSKY_USERNAME", "OPENSKY_PASSWORD", "OPENSKY_CONF"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(opensky, "_REPO_ROOT", tmp_path / "no-repo")
    return tmp_path


def _write_conf(path, user="alice", password="s3cr%t"):
    path.write_text(f"[opensky]\nusername = {user}\npassword = {password}\n", encoding="utf-8")
    return path


def test_credentials_env_wins_over_conf(isolated_creds, monkeypatch):
    from mountaincarve.adsb.opensky import Credentials

    _write_conf(isolated_creds / "opensky.conf")
    monkeypatch.setenv("OPENSKY_USERNAME", "bob")
    monkeypatch.setenv("OPENSKY_PASSWORD", "pw")
    creds = Credentials.discover()
    assert (creds.username, creds.source) == ("bob", "environment")
    assert "pw" not in repr(creds)


def test_credentials_from_cwd_then_repo_root(isolated_creds, monkeypatch):
    from mountaincarve.adsb import opensky

    repo = isolated_creds / "repo"
    repo.mkdir()
    (repo / "pyproject.toml").write_text("")
    _write_conf(repo / "opensky.conf", user="rooted")
    monkeypatch.setattr(opensky, "_REPO_ROOT", repo)
    assert opensky.Credentials.discover().username == "rooted"

    _write_conf(isolated_creds / "opensky.conf")  # cwd takes precedence
    creds = opensky.Credentials.discover()
    assert creds.username == "alice" and creds.password == "s3cr%t"  # no % interpolation


def test_credentials_explicit_conf_and_errors(isolated_creds, monkeypatch):
    from mountaincarve.adsb.opensky import Credentials, OpenSkyAuthError

    with pytest.raises(OpenSkyAuthError, match="No OpenSky credentials"):
        Credentials.discover()
    monkeypatch.setenv("OPENSKY_CONF", str(isolated_creds / "missing.conf"))
    with pytest.raises(OpenSkyAuthError, match="missing file"):
        Credentials.discover()
    conf = isolated_creds / "other.conf"
    conf.write_text("[opensky]\nusername = x\n", encoding="utf-8")
    monkeypatch.setenv("OPENSKY_CONF", str(conf))
    with pytest.raises(OpenSkyAuthError, match="needs"):
        Credentials.discover()
    _write_conf(conf, user="explicit")
    assert Credentials.discover().username == "explicit"
    _write_conf(conf, user='"quoted"', password="'p w'")
    creds = Credentials.discover()
    assert (creds.username, creds.password) == ("quoted", "p w")


def test_auth_error_aborts_download(tmp_path):
    from mountaincarve.adsb.opensky import OpenSkyAuthError

    class BadAuth:
        calls = 0

        def run(self, sql):
            BadAuth.calls += 1
            raise OpenSkyAuthError("rejected")

    with pytest.raises(OpenSkyAuthError):
        download_states(BadAuth(), AdsbStore(tmp_path, "KDFW"), [T0, T0 + 3600],
                        StatesRequest.around(KDFW, 80.0))
    assert BadAuth.calls == 1
