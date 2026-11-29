# ruff: noqa: E501  (markdown table header)
"""Summarize the seasonal KDFW demand batch into README.md + one <day>.md per day.

Reads the ADS-B store (``./data/adsb/KDFW`` by default) written by run.ps1. Each day's
demand is the KDFW local day [00:00, 24:00) America/Chicago. Arrivals whose entry was
not observed are counted and reported separately from transit statistics (plan §3.2).

    uv run python output/2026-11-29_1053_kdfw_seasonal_demand/summarize.py
"""

from __future__ import annotations

import datetime as dt
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from mountaincarve.adsb.airports import KDFW
from mountaincarve.adsb.demand import load_demand
from mountaincarve.adsb.store import AdsbStore, default_data_dir, read_meta
from mountaincarve.adsb.timewindow import utc_hours

BATCH = Path(__file__).resolve().parent
DAYS = [
    "2025-11-19", "2025-12-17", "2026-01-14", "2026-02-18", "2026-03-18", "2026-04-15",
    "2026-05-13", "2026-06-17", "2026-07-15", "2026-08-12", "2026-09-16", "2026-10-14",
]
TZ = ZoneInfo(KDFW.timezone)
LEAD_IN = dt.timedelta(hours=2)


def flow(runway: str) -> str:
    num = int(runway[:2])
    return {13: "diag-SE", 31: "diag-NW"}.get(num, "south" if num in (17, 18) else "north")


def corner(bearing: float) -> str:
    # DFW arrival cornerposts sit roughly NE / SE / SW / NW of the airport.
    return ("NE", "SE", "SW", "NW")[int((bearing % 360) // 90)]


def summarize_day(store: AdsbStore, day: str) -> dict:
    d = dt.date.fromisoformat(day)
    t0 = dt.datetime(d.year, d.month, d.day, tzinfo=TZ)
    t1 = t0 + dt.timedelta(days=1)  # local calendar day (24 h; no DST change on these days)
    hours = utc_hours((t0 - LEAD_IN).astimezone(dt.UTC), t1.astimezone(dt.UTC))
    metas = [read_meta(store.states_path(h)) for h in hours]
    have = [m for m in metas if m is not None]
    rows = sum(m.get("rows", 0) for m in have)
    dm = load_demand(store, t0.astimezone(dt.UTC), t1.astimezone(dt.UTC))
    obs = dm[dm["entry_observed"]] if len(dm) else dm
    local_hour = pd.to_datetime(dm["landing_time"], unit="s", utc=True).dt.tz_convert(TZ).dt.hour
    hourly = local_hour.value_counts().reindex(range(24), fill_value=0)
    return {
        "day": day,
        "weekday": d.strftime("%a"),
        "hours_have": len(have),
        "hours_total": len(hours),
        "state_rows": rows,
        "arrivals": len(dm),
        "entry_unobserved": int((~dm["entry_observed"]).sum()) if len(dm) else 0,
        "go_arounds": int(dm["n_go_arounds"].sum()) if len(dm) else 0,
        "peak_hour_arrivals": int(hourly.max()) if len(dm) else 0,
        "peak_hour_local": int(hourly.idxmax()) if len(dm) else None,
        "transit_min_median": float(np.median(obs["transit_s"]) / 60) if len(obs) else np.nan,
        "transit_min_p90": float(np.percentile(obs["transit_s"], 90) / 60) if len(obs) else np.nan,
        "runways": dm["runway"].value_counts().sort_index().to_dict() if len(dm) else {},
        "flows": dm["runway"].map(flow).value_counts().to_dict() if len(dm) else {},
        "corners": (obs["entry_bearing_deg"].map(corner).value_counts().reindex(
            ["NE", "SE", "SW", "NW"], fill_value=0).to_dict() if len(obs) else {}),
        "hourly": hourly.tolist(),
    }


def fmt_counts(d: dict) -> str:
    return ", ".join(f"{k} {v}" for k, v in d.items()) or "-"


def write_day_md(s: dict) -> None:
    complete = s["hours_have"] == s["hours_total"]
    lines = [
        f"# KDFW demand {s['day']} ({s['weekday']})",
        "",
        f"- Window: local {s['day']} 00:00-24:00 America/Chicago (+2 h lead-in for entries)",
        f"- State hours on disk: {s['hours_have']}/{s['hours_total']}"
        + ("" if complete else "  **INCOMPLETE: re-run run.ps1 to fill missing hours**"),
        f"- State rows: {s['state_rows']:,}",
        f"- Arrivals: **{s['arrivals']}**; go-arounds: {s['go_arounds']}",
        f"- Peak hour: {s['peak_hour_arrivals']} arrivals at {s['peak_hour_local']}:00 local",
        f"- Runways: {fmt_counts(s['runways'])}",
        f"- Flow (by landings): {fmt_counts(s['flows'])}",
        "",
        "Entry-observed arrivals only:",
        f"- Transit entry (50 NM) to threshold: median {s['transit_min_median']:.1f} min, "
        f"p90 {s['transit_min_p90']:.1f} min",
        f"- Entry quadrant (bearing from ARP): {fmt_counts(s['corners'])}",
        "",
        f"Reported separately: **{s['entry_unobserved']}** arrivals with entry not observed "
        "(track first seen inside 50 NM; excluded from transit/quadrant stats).",
        "",
        "Arrivals per local hour (00-23):",
        "",
        "```",
        " ".join(f"{h:>3}" for h in range(24)),
        " ".join(f"{n:>3}" for n in s["hourly"]),
        "```",
        "",
    ]
    (BATCH / f"{s['day']}.md").write_text("\n".join(lines), encoding="utf-8")


README_HEAD = """# 2026-11-29_1053 KDFW seasonal arrival demand

Twelve 24-hour KDFW arrival-demand sets, one per month from Nov 2025 to Oct 2026. They are
built from OpenSky ADS-B with `mountaincarve-adsb` (commit 6db9c5d defaults: 60 NM box, 10 s
sampling, airborne, <= 30,000 ft; entry circle 50 NM).

**Day selection:** the Wednesday nearest the 15th of each month. A fixed mid-week weekday
isolates the seasonal effect from the weekly cycle. Mid-month avoids holiday peaks:
Thanksgiving week, the Christmas/New Year rush, July 4 and the Monday federal holidays.
**Exception, November:** 2025-11-19 replaces 2025-11-12 (see Notes).
Each day is the local day 00:00-24:00 America/Chicago, downloaded from 22:00 the evening
before so arrivals just after midnight have their entry observed.

**Reproduce:** `powershell -File output/2026-11-29_1053_kdfw_seasonal_demand/run.ps1`
(sequential, one hour per query, two passes to retry failures). Then run `summarize.py`.
Logs are in `logs/`. Data is in `data/adsb/KDFW/` (gitignored). Load a day with
`load_demand(AdsbStore(Path("data"), "KDFW"), t0_utc, t1_utc)`.

Arrivals with entry not observed are reported separately. They are excluded from
the transit statistics.

| Day | Hours | Arrivals | Entry not observed | Go-arounds | Peak/h (local) | Transit median / p90 (min) | Flow | Details |
| :--- | :---: | ---: | ---: | ---: | :---: | :---: | :--- | :--- |
"""


README_NOTES = """
## Notes

- **Run:** 312 hourly queries (12 × 26 h), all succeeded on the first pass; the second pass
  skipped them all. Total 41 min, sequential. 2025-11-19 was fetched later the same way:
  26 queries, under 2 min. States ~170 MB, demand ~3 MB on disk.
- **November swap.** The original November day, 2025-11-12, had 837 arrivals against
  918-1,116 on the other days. It fell inside the FAA's emergency flight reductions at 40
  high-volume airports, DFW included, during the autumn 2025 government shutdown. It was
  replaced by 2025-11-19, after the reductions ended and a week before Thanksgiving.
  2025-11-12 is still on disk with its log (`logs/2025-11-12.log`), but is not part of
  the set.
- **Flow mix:** most days are south flow (17C/18R plus 17L, some 13R). 2026-01-14 is north flow
  (35C/36L). 2026-02-18 switched flow during the day (~half south, ~half north). This gives the
  bank both configurations.
- **Go-arounds:** 2025-12-17 has 13, against 0-5 on the other days, probably weather.
- **Entry not observed** (1-8 per day) are mostly arrivals from nearby airports or tracks that
  start inside 50 NM. They are listed in each day's file and excluded from the transit
  statistics.
"""


def main() -> None:
    store = AdsbStore(default_data_dir(), KDFW.icao)
    rows = []
    for day in DAYS:
        s = summarize_day(store, day)
        write_day_md(s)
        rows.append(
            f"| {s['day']} {s['weekday']} | {s['hours_have']}/{s['hours_total']} | {s['arrivals']} "
            f"| {s['entry_unobserved']} | {s['go_arounds']} "
            f"| {s['peak_hour_arrivals']} ({s['peak_hour_local']}:00) "
            f"| {s['transit_min_median']:.1f} / {s['transit_min_p90']:.1f} "
            f"| {fmt_counts(s['flows'])} | [{s['day']}.md]({s['day']}.md) |"
        )
        print(rows[-1])
    (BATCH / "README.md").write_text(
        README_HEAD + "\n".join(rows) + "\n" + README_NOTES, encoding="utf-8"
    )


if __name__ == "__main__":
    main()
