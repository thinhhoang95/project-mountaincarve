"""Chart-neutral edit grammar (plan §3.1).

Each aircraft gets a short chain of at most ``MAX_TOKENS`` edits; a deterministic
stabilized join onto the extended final (``-x`` in the FAF frame) is appended
after the last token.
"""

from __future__ import annotations

from dataclasses import dataclass

MAX_TOKENS = 2

SPEED_DELTAS_KT: tuple[int, ...] = (-30, -20, -10, 10, 20, 30)
VECTOR_DELTAS_DEG: tuple[int, ...] = (-90, -60, -45, -30, -20, 20, 30, 45, 60, 90)
VECTOR_DIST_RANGE_NM: tuple[float, float] = (2.0, 15.0)
JOIN_INTERCEPT_DEG: tuple[int, ...] = (20, 30)
JOIN_MIN_DIST_NM = 4.0


@dataclass(frozen=True)
class Speed:
    t_start: float  # s after wave entry of this aircraft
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
class EditChain:
    tokens: tuple[Token, ...] = ()
    join: StabilizedJoin = StabilizedJoin()

    def __post_init__(self) -> None:
        if len(self.tokens) > MAX_TOKENS:
            raise ValueError(f"edit chain capped at {MAX_TOKENS} tokens")
        if any(b.t_start < a.t_start for a, b in zip(self.tokens, self.tokens[1:], strict=False)):
            raise ValueError("tokens must be ordered by t_start")

    @property
    def n_tokens(self) -> int:
        """``L_i``, the clearance-count term in ``J_ops``."""
        return len(self.tokens)
