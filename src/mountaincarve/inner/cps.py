"""Constrained position shifting and FAF slot targeting (plan §3.3).

Ranks and steps are 1-based. Every aircraft's final position ``m(i)`` must lie
in ``[r0(i) - cps, r0(i) + cps]`` where ``r0`` is its FCFS rank by nominal FAF ETA.
"""

from __future__ import annotations

import math
from collections.abc import Hashable, Iterable, Mapping


def cps_candidates[K: Hashable](
    step: int, unscheduled: Mapping[K, int], cps: int
) -> list[K] | None:
    """Aircraft allowed at ``step`` given their FCFS ranks, or ``None`` to prune.

    - Prune if any unscheduled aircraft has missed its deadline ``r0 + cps < step``,
      or if two aircraft share deadline ``step`` (only one can be placed).
    - If exactly one aircraft has deadline ``step`` it is forced.
    - Otherwise every unscheduled aircraft with ``r0 <= step + cps`` is eligible.
    """
    forced = []
    for k, r0 in unscheduled.items():
        d = r0 + cps
        if d < step:
            return None
        if d == step:
            forced.append(k)
    if len(forced) > 1:
        return None
    if forced:
        return forced
    return [k for k, r0 in unscheduled.items() if r0 <= step + cps]


def separation_time(leaders: Iterable[tuple[float, float]]) -> float:
    """Earliest separation-legal FAF time ``max_p (t_p + dt_sep(p, i))``; ``-inf`` if no leader.

    ``leaders`` yields ``(t_p, dt_sep(p, i))`` for the already-scheduled aircraft.
    """
    return max((t + dt for t, dt in leaders), default=-math.inf)


def target_slot(t_sep: float, t_min: float, t_max: float) -> float | None:
    """Beam-state FAF target ``max(t_min, t_sep)``, or ``None`` if ``t_sep > t_max`` (prune)."""
    if t_sep > t_max:
        return None
    return max(t_min, t_sep)
