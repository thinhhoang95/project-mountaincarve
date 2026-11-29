"""Airport reference data for ADS-B demand extraction.

Runway ends are landing thresholds (true-course heading toward the opposite end).
KDFW thresholds come from the FAA runway table used in project-rustlingtree
(``data/kdfw_procs/kdfw-runways.txt``); displaced thresholds are ignored.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

EARTH_RADIUS_M = 6_371_000.0
M_PER_NM = 1_852.0
FT_PER_M = 1.0 / 0.3048


@dataclass(frozen=True)
class RunwayEnd:
    ident: str  # e.g. "17C"
    lat: float  # threshold, deg
    lon: float
    heading_deg: float  # true course from this threshold toward the opposite end


@dataclass(frozen=True)
class Airport:
    icao: str
    lat: float  # aerodrome reference point, deg
    lon: float
    elevation_ft: float
    timezone: str  # IANA, used to interpret naive CLI times
    runways: tuple[RunwayEnd, ...]

    def runway(self, ident: str) -> RunwayEnd:
        for rwy in self.runways:
            if rwy.ident == ident:
                return rwy
        raise KeyError(f"{self.icao} has no runway end {ident!r}")


def bearing_deg(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Initial true bearing from point 1 to point 2 (deg, [0, 360))."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dl = math.radians(lon2 - lon1)
    y = math.sin(dl) * math.cos(p2)
    x = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)
    return math.degrees(math.atan2(y, x)) % 360.0


def _runway_pair(
    ident_a: str, lat_a: float, lon_a: float, ident_b: str, lat_b: float, lon_b: float
) -> tuple[RunwayEnd, RunwayEnd]:
    return (
        RunwayEnd(ident_a, lat_a, lon_a, bearing_deg(lat_a, lon_a, lat_b, lon_b)),
        RunwayEnd(ident_b, lat_b, lon_b, bearing_deg(lat_b, lon_b, lat_a, lon_a)),
    )


_KDFW_PAIRS = (
    ("13L", 32.91255472222222, -97.02147836111111, "31R", 32.89498111111111, -97.00084377777777),
    ("13R", 32.90957563888889, -97.08313222222222, "31L", 32.89026988888889, -97.06327647222221),
    ("17L", 32.89832038888889, -97.00977861111112, "35R", 32.87495930555556, -97.00990794444445),
    ("17C", 32.915706694444445, -97.02597491666667, "35C", 32.87887877777778, -97.02617166666667),
    ("17R", 32.91572211111111, -97.0298835, "35L", 32.87889452777778, -97.03008022222222),
    ("18L", 32.91579958333333, -97.05073641666667, "36R", 32.878971444444446, -97.05092588888888),
    ("18R", 32.915813194444446, -97.05464552777778, "36L", 32.878985916666664, -97.05483341666667),
)

KDFW = Airport(
    icao="KDFW",
    lat=32.896828,
    lon=-97.037997,
    elevation_ft=607.0,
    timezone="America/Chicago",
    runways=tuple(end for pair in _KDFW_PAIRS for end in _runway_pair(*pair)),
)

AIRPORTS: dict[str, Airport] = {KDFW.icao: KDFW}


def get_airport(icao: str) -> Airport:
    try:
        return AIRPORTS[icao.upper()]
    except KeyError:
        known = ", ".join(sorted(AIRPORTS))
        msg = f"unknown airport {icao!r} (known: {known}); add it to airports.py"
        raise KeyError(msg) from None
