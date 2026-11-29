# 2026-11-29_1053 KDFW seasonal arrival demand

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
| 2025-11-19 Wed | 26/26 | 976 | 2 | 3 | 99 (8:00) | 16.9 / 23.0 | south 947, diag-SE 28, diag-NW 1 | [2025-11-19.md](2025-11-19.md) |
| 2025-12-17 Wed | 26/26 | 986 | 5 | 13 | 93 (8:00) | 18.4 / 24.4 | south 985, diag-SE 1 | [2025-12-17.md](2025-12-17.md) |
| 2026-01-14 Wed | 26/26 | 918 | 3 | 1 | 78 (15:00) | 19.2 / 24.2 | north 882, diag-NW 30, south 6 | [2026-01-14.md](2026-01-14.md) |
| 2026-02-18 Wed | 26/26 | 922 | 4 | 2 | 83 (19:00) | 17.2 / 23.3 | south 487, north 400, diag-NW 23, diag-SE 12 | [2026-02-18.md](2026-02-18.md) |
| 2026-03-18 Wed | 26/26 | 1038 | 3 | 3 | 87 (17:00) | 16.6 / 22.6 | south 1005, diag-SE 31, diag-NW 2 | [2026-03-18.md](2026-03-18.md) |
| 2026-04-15 Wed | 26/26 | 1028 | 4 | 1 | 77 (8:00) | 18.2 / 22.3 | south 991, diag-SE 37 | [2026-04-15.md](2026-04-15.md) |
| 2026-05-13 Wed | 26/26 | 1039 | 3 | 0 | 81 (8:00) | 15.6 / 20.8 | south 1018, diag-SE 21 | [2026-05-13.md](2026-05-13.md) |
| 2026-06-17 Wed | 26/26 | 1116 | 8 | 3 | 84 (19:00) | 16.2 / 21.9 | south 1060, diag-SE 55, diag-NW 1 | [2026-06-17.md](2026-06-17.md) |
| 2026-07-15 Wed | 26/26 | 1092 | 4 | 5 | 84 (8:00) | 15.9 / 21.4 | south 1050, diag-SE 41, diag-NW 1 | [2026-07-15.md](2026-07-15.md) |
| 2026-08-12 Wed | 26/26 | 1024 | 2 | 2 | 80 (8:00) | 16.4 / 20.9 | south 997, diag-SE 27 | [2026-08-12.md](2026-08-12.md) |
| 2026-09-16 Wed | 26/26 | 1018 | 7 | 2 | 82 (8:00) | 15.8 / 20.8 | south 918, diag-SE 99, diag-NW 1 | [2026-09-16.md](2026-09-16.md) |
| 2026-10-14 Wed | 26/26 | 1108 | 5 | 2 | 81 (17:00) | 17.4 / 21.2 | south 1022, diag-SE 86 | [2026-10-14.md](2026-10-14.md) |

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
