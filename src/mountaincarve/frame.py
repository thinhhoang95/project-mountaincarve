"""FAF-frame coordinate wrapper over Strangetide geodesy (plan §2, §6 M0).

The FAF frame is a right-handed local tangent frame centered at the Final Approach
Fix (FAF) of a runway:

- Origin ``(0, 0)`` is at the FAF (e.g. 5 NM upstream of the landing threshold
  along the extended centerline).
- ``+x`` points along the runway landing course (toward the threshold), so the
  extended final approach axis lies along ``-x`` (matching ``grid.py`` and
  ``inner/grammar.py``).
- ``+y`` points 90 degrees left of the runway landing course.
- Horizontal coordinates ``(x, y)`` are in nautical miles (NM); altitude ``z``
  is in feet MSL.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from numpy.typing import ArrayLike, NDArray

from mountaincarve._strangetide import load_strangetide
from mountaincarve.adsb.airports import Airport, M_PER_NM, RunwayEnd

DEFAULT_FAF_DIST_NM = 5.0


@dataclass(frozen=True)
class FafFrame:
    """Bidirectional transform between WGS-84 ``(lat, lon)`` and FAF ``(x_nm, y_nm)``."""

    faf_lat: float
    faf_lon: float
    runway_heading_deg: float  # true course toward threshold (+x axis)
    faf_dist_nm: float = DEFAULT_FAF_DIST_NM
    threshold_lat: float | None = None
    threshold_lon: float | None = None

    def __post_init__(self) -> None:
        st = load_strangetide()
        ltp = st.geo.LocalTangentPlane(st.LatLon(self.faf_lat, self.faf_lon))
        hdg_rad = math.radians(self.runway_heading_deg)
        # Unit vector of +x in (east, north)
        ux = math.sin(hdg_rad)
        uy = math.cos(hdg_rad)
        # Unit vector of +y (90 deg left of +x) in (east, north): (-uy, ux)
        object.__setattr__(self, "_ltp", ltp)
        object.__setattr__(self, "_ux", ux)
        object.__setattr__(self, "_uy", uy)

    @classmethod
    def from_runway(
        cls,
        runway: RunwayEnd,
        faf_dist_nm: float = DEFAULT_FAF_DIST_NM,
    ) -> FafFrame:
        """Place the FAF ``faf_dist_nm`` upstream of ``runway`` threshold."""
        st = load_strangetide()
        back_course = (runway.heading_deg + 180.0) % 360.0
        res = st.geo.direct(
            st.LatLon(runway.lat, runway.lon),
            back_course,
            faf_dist_nm * M_PER_NM,
        )
        return cls(
            faf_lat=float(res.point.lat_deg),
            faf_lon=float(res.point.lon_deg),
            runway_heading_deg=float(runway.heading_deg),
            faf_dist_nm=faf_dist_nm,
            threshold_lat=runway.lat,
            threshold_lon=runway.lon,
        )

    @classmethod
    def from_airport(
        cls,
        airport: Airport,
        runway_ident: str,
        faf_dist_nm: float = DEFAULT_FAF_DIST_NM,
    ) -> FafFrame:
        return cls.from_runway(airport.runway(runway_ident), faf_dist_nm=faf_dist_nm)

    def to_faf(self, lat_deg: float, lon_deg: float) -> tuple[float, float]:
        """Convert a single ``(lat, lon)`` to ``(x_nm, y_nm)`` in the FAF frame."""
        st = load_strangetide()
        e_m, n_m = self._ltp.forward(st.LatLon(lat_deg, lon_deg))
        x_nm = (e_m * self._ux + n_m * self._uy) / M_PER_NM
        y_nm = (-e_m * self._uy + n_m * self._ux) / M_PER_NM
        return float(x_nm), float(y_nm)

    def to_faf_many(
        self, lat_deg: ArrayLike, lon_deg: ArrayLike
    ) -> tuple[NDArray[np.float64], NDArray[np.float64]]:
        """Vectorized ``(lat, lon)`` arrays -> ``(x_nm, y_nm)`` arrays."""
        lats = np.asarray(lat_deg, dtype=float)
        lons = np.asarray(lon_deg, dtype=float)
        if lats.size == 0:
            return np.empty(0, dtype=float), np.empty(0, dtype=float)
        e_m, n_m = self._ltp.forward_many(lats, lons)
        x_nm = (e_m * self._ux + n_m * self._uy) / M_PER_NM
        y_nm = (-e_m * self._uy + n_m * self._ux) / M_PER_NM
        return x_nm, y_nm

    def to_latlon(self, x_nm: float, y_nm: float) -> tuple[float, float]:
        """Convert a single FAF ``(x_nm, y_nm)`` to ``(lat_deg, lon_deg)``."""
        x_m = x_nm * M_PER_NM
        y_m = y_nm * M_PER_NM
        e_m = x_m * self._ux - y_m * self._uy
        n_m = x_m * self._uy + y_m * self._ux
        ll = self._ltp.reverse(e_m, n_m)
        return float(ll.lat_deg), float(ll.lon_deg)

    def to_latlon_many(
        self, x_nm: ArrayLike, y_nm: ArrayLike
    ) -> tuple[NDArray[np.float64], NDArray[np.float64]]:
        """Vectorized FAF ``(x_nm, y_nm)`` -> ``(lat_deg, lon_deg)`` arrays."""
        xs = np.asarray(x_nm, dtype=float) * M_PER_NM
        ys = np.asarray(y_nm, dtype=float) * M_PER_NM
        if xs.size == 0:
            return np.empty(0, dtype=float), np.empty(0, dtype=float)
        e_m = xs * self._ux - ys * self._uy
        n_m = xs * self._uy + ys * self._ux
        lats, lons = self._ltp.reverse_many(e_m, n_m)
        return np.asarray(lats, dtype=float), np.asarray(lons, dtype=float)

    def faf_angle_to_true_heading(self, angle_rad: float) -> float:
        """Convert math angle in FAF frame (0 along +x, +CCW toward +y) to true heading [0, 360)."""
        return (self.runway_heading_deg - math.degrees(angle_rad)) % 360.0

    def true_heading_to_faf_angle(self, heading_deg: float) -> float:
        """Convert true heading (deg CW from north) to math angle in FAF frame (rad, +CCW from +x)."""
        diff = (self.runway_heading_deg - heading_deg + 180.0) % 360.0 - 180.0
        return math.radians(diff)
