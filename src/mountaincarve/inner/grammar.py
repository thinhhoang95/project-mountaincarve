"""Chart-neutral edit grammar (plan §3.1).

Each aircraft gets a short chain of at most ``MAX_TOKENS`` edits; a deterministic
stabilized join onto the extended final (``-x`` in the FAF frame) is appended
after the last token.

Activation semantics (as implemented by ``inner.simulator.build_edit_geometry``):

* One nominal clock: ground speed is estimated from the chain's descent CAS, and
  ``t_start`` is seconds on that clock from the aircraft's wave entry.
* ``Speed`` sets a single constant descent CAS for the whole rollout; ``t_start``
  must be ``0``. A ``Speed`` with ``t_start != 0`` makes the geometry invalid
  (Strangetide has no per-leg "change speed at this station" primitive: a leg
  speed window is a crossing constraint with anticipated deceleration, and cannot
  raise speed).
* ``Vector`` / ``Arc`` start at ``max(t_start, time the previous token
  completed)``; a token whose ``t_start`` has already passed starts as soon as
  the previous one finishes. The effective starts are reported in
  ``EditGeometry.token_start_s`` (one entry per token, ``0.0`` for ``Speed``).
  A token whose start lies beyond the reference leg is invalid.
* ``StabilizedJoin.s_join_nm`` is the length of stabilized final actually flown
  before the FAF (|y| small, track on the inbound course); the final RF is tangent at the specified station.
"""

from __future__ import annotations

from dataclasses import dataclass

MAX_TOKENS = 2
MAX_STRUCTURAL = 3

SPEED_DELTAS_KT: tuple[int, ...] = (-30, -20, -10, 10, 20, 30)
VECTOR_DELTAS_DEG: tuple[int, ...] = (-90, -60, -45, -30, -20, 20, 30, 45, 60, 90)
VECTOR_DIST_RANGE_NM: tuple[float, float] = (2.0, 15.0)
JOIN_INTERCEPT_DEG: tuple[int, ...] = (20, 30)
JOIN_MIN_DIST_NM = 4.0
MAX_OFFSET_NM = 25.0


@dataclass(frozen=True)
class Speed:
    t_start: float  # s after wave entry; must be 0 (constant descent CAS, see module docstring)
    cas_kt: float


@dataclass(frozen=True)
class Vector:
    t_start: float
    delta_hdg_deg: float
    dist_nm: float

    def __post_init__(self) -> None:
        lo, hi = VECTOR_DIST_RANGE_NM
        if not lo <= self.dist_nm <= hi:
            raise ValueError(f"VECTOR leg length {self.dist_nm} NM outside [{lo}, {hi}]")


@dataclass(frozen=True)
class Arc:
    t_start: float
    radius_nm: float  # must satisfy R >= R_min(CAS); checked by the pre-screen
    sweep_deg: float  # signed: + left, - right


Token = Speed | Vector | Arc


@dataclass(frozen=True)
class StabilizedJoin:
    s_join_nm: float = JOIN_MIN_DIST_NM  # distance before FAF where the final is intercepted
    intercept_deg: float = 30.0

    def __post_init__(self) -> None:
        if self.s_join_nm < JOIN_MIN_DIST_NM:
            raise ValueError(f"stabilized final must be >= {JOIN_MIN_DIST_NM} NM")
        if self.intercept_deg not in JOIN_INTERCEPT_DEG:
            raise ValueError(f"intercept angle must be one of {JOIN_INTERCEPT_DEG}")


@dataclass(frozen=True)
class Dogleg:
    """A signed perpendicular offset on the base approach to the tangent turn."""
    s: float
    d_nm: float

    def __post_init__(self) -> None:
        if not 0 < self.s < 1 or not -MAX_OFFSET_NM <= self.d_nm <= MAX_OFFSET_NM:
            raise ValueError("dogleg requires 0 < s < 1 and |d| <= 25 NM")


@dataclass(frozen=True, order=True)
class Fix:
    """An absolute 2D waypoint (NM in FAF frame) used for shared-trunk intercept-and-reuse."""
    x_nm: float
    y_nm: float


StructuralEdit = Dogleg | Fix


@dataclass(frozen=True)
class EditChain:
    tokens: tuple[Token, ...] = ()
    join: StabilizedJoin = StabilizedJoin()
    structural: tuple[StructuralEdit, ...] = ()

    def __post_init__(self) -> None:
        if len(self.structural) > MAX_STRUCTURAL:
            raise ValueError(f"at most {MAX_STRUCTURAL} structural waypoints")
        doglegs = [pt for pt in self.structural if isinstance(pt, Dogleg)]
        if any(a.s >= b.s for a, b in zip(doglegs, doglegs[1:])):
            raise ValueError("dogleg stations must be strictly increasing")
        if len(self.tokens) > MAX_TOKENS:
            raise ValueError(f"edit chain capped at {MAX_TOKENS} tokens")
        if any(b.t_start < a.t_start for a, b in zip(self.tokens, self.tokens[1:], strict=False)):
            raise ValueError("tokens must be ordered by t_start")

    @property
    def n_tokens(self) -> int:
        """``L_i``, the clearance-count term in ``J_ops``."""
        return self.n_tactical + self.n_structural

    @property
    def n_structural(self) -> int:
        return len(self.structural)

    @property
    def n_tactical(self) -> int:
        return len(self.tokens)
