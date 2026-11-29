"""Candidate edit-chain generator (<=50% Motif Archive + quota'd exploratory, plan §3.3, §5)."""

from __future__ import annotations

from itertools import zip_longest
from typing import Protocol

import numpy as np

from mountaincarve.env import ArrivalFlight
from mountaincarve.inner.grammar import (
    JOIN_INTERCEPT_DEG,
    SPEED_DELTAS_KT,
    VECTOR_DELTAS_DEG,
    Arc,
    EditChain,
    Speed,
    StabilizedJoin,
    Vector,
)


class MotifLookup(Protocol):
    """Protocol satisfied by ``outer.motifs.MotifArchive``."""

    def query(self, entry_fix: str, delay_s: float, limit: int = 8) -> list[EditChain]: ...


def _snap_cas(cas_kt: float) -> float:
    return float(np.clip(round(cas_kt / 5.0) * 5.0, 190.0, 290.0))


def generate_candidates(
    flight: ArrivalFlight,
    dt_req_s: float,
    *,
    motif_archive: MotifLookup | None = None,
    rng: np.random.Generator | None = None,
    n_candidates: int = 40,
    expanded: bool = False,
) -> list[EditChain]:
    """Generate up to ``n_candidates`` ``EditChain``s roughly targeting ``dt_req_s`` delay.

    The budget is split by explicit family quotas (no first-come-first-served starvation):
    recycled motifs take at most 50%; the rest goes to the nominal chain, a small core of
    join/speed chains, and guaranteed shares of 1-token VECTOR, 1-token ARC and 2-token
    chains. Unused quota and the remainder are filled by random exploratory edits.
    Motifs come first in the returned list, then the nominal chain.
    """
    if rng is None:
        rng = np.random.default_rng(0)
    if n_candidates < 1:
        return []

    seen: set[EditChain] = set()
    out: list[EditChain] = []

    def add(ch: EditChain) -> bool:
        if ch in seen:
            return False
        seen.add(ch)
        out.append(ch)
        return True

    # 1. Recycled motifs (at most 50% of the budget; none when the budget is one slot)
    half = n_candidates // 2
    if motif_archive is not None and half > 0:
        for ch in motif_archive.query(flight.entry_fix, dt_req_s, limit=half):
            if len(out) >= half:
                break
            add(ch)
        if len(out) < half:
            for offset in (-30.0, 30.0):
                for ch in motif_archive.query(flight.entry_fix, dt_req_s + offset, limit=4):
                    if len(out) >= half:
                        break
                    add(ch)

    # 2. The nominal chain is always present
    add(EditChain())

    # 3. Build each fresh family as an ordered pool (priority order, rng-deterministic)
    def join(sj: float, inc: float = 30.0) -> StabilizedJoin:
        return StabilizedJoin(s_join_nm=sj, intercept_deg=inc)

    core: list[EditChain] = []
    sjs = (6.0, 9.0, 12.0, 16.0, 20.0) if (dt_req_s > 40.0 or expanded) else (6.0, 9.0)
    for sj in sjs:
        core.append(EditChain(join=join(sj)))
    for d_cas in SPEED_DELTAS_KT:
        cas = _snap_cas(flight.entry_cas_kt + d_cas)
        core.append(EditChain(tokens=(Speed(0.0, cas),)))
        if d_cas <= -20 and (dt_req_s > 50.0 or expanded):
            for sj in (10.0, 15.0, 20.0):
                core.append(EditChain(tokens=(Speed(0.0, cas),), join=join(sj)))

    # Rule of thumb: at ~300 kt GS (~0.083 NM/s), 1 NM extra track ~= 12 s delay.
    t_starts = (20.0, 60.0, 110.0) if not expanded else (15.0, 45.0, 85.0, 130.0)
    join_dists = (4.0, 6.0, 8.0) if not expanded else (4.0, 6.0, 8.0, 11.0)
    if dt_req_s <= 20.0:
        dists = (3.0, 5.0, 7.0)
        angles = (-30, -20, 20, 30, -45, 45)
    elif dt_req_s <= 80.0:
        dists = (4.0, 7.0, 10.0)
        angles = (-60, -45, -30, 30, 45, 60)
    else:
        dists = (8.0, 11.0, 14.5)
        angles = (-90, -60, -45, 45, 60, 90)
    if expanded:
        dists = (4.0, 8.0, 12.0, 15.0)
        angles = VECTOR_DELTAS_DEG

    def pick(seq: tuple[float, ...]) -> float:
        return seq[int(rng.integers(0, len(seq)))]

    vec: list[EditChain] = []
    for d in dists:  # every angle once per leg length, so early picks span the angles
        for ang in angles:
            vec.append(
                EditChain(
                    tokens=(Vector(pick(t_starts), float(ang), float(d)),),
                    join=join(pick(join_dists)),
                )
            )

    arc_radii = (3.5, 5.0)
    arc_sweeps = (-60.0, -35.0, 35.0, 60.0) if dt_req_s < 80.0 else (-90.0, -60.0, 60.0, 90.0)
    arcs: list[EditChain] = []
    for rad in arc_radii:
        for sw in arc_sweeps:
            arcs.append(EditChain(tokens=(Arc(pick(t_starts), rad, sw),)))

    two_vv: list[EditChain] = []
    if dt_req_s > 60.0 or expanded:
        for ang1 in (-90.0, -60.0, 60.0, 90.0):
            for d1 in (10.0, 14.0):
                ang2 = -ang1 if abs(ang1) == 90.0 else (-45.0 if ang1 > 0 else 45.0)
                two_vv.append(
                    EditChain(
                        tokens=(Vector(30.0, ang1, d1), Vector(140.0, ang2, d1)),
                        join=join(6.0),
                    )
                )
    slow_cas = _snap_cas(flight.entry_cas_kt - 25.0)
    fast_cas = _snap_cas(flight.entry_cas_kt + 20.0)
    target_cas = slow_cas if dt_req_s > 15.0 else fast_cas
    two_sv: list[EditChain] = []
    for d in (dists[-1], dists[len(dists) // 2]):
        for ang in (-90, -60, -45, 45, 60, 90):
            inc = float(JOIN_INTERCEPT_DEG[int(rng.integers(0, len(JOIN_INTERCEPT_DEG)))])
            two_sv.append(
                EditChain(
                    tokens=(
                        Speed(0.0, target_cas),
                        Vector(pick(t_starts), float(ang), float(d)),
                    ),
                    join=join(pick(join_dists), inc),
                )
            )
    two: list[EditChain] = []  # interleaved so both 2-token kinds get early slots
    for a, b in zip_longest(two_vv, two_sv):
        two.extend(c for c in (a, b) if c is not None)

    # 4. Quotas over the budget left after motifs and the nominal chain
    remaining = n_candidates - len(out)
    if remaining > 0:
        min_vec = 4 if n_candidates >= 24 else 1
        min_arc = 2 if n_candidates >= 24 else 1
        q_vec = min(max(min_vec, int(0.30 * remaining)), remaining)
        q_arc = min(max(min_arc, int(0.15 * remaining)), remaining - q_vec)
        q_two = int(0.20 * remaining)
        q_core = int(0.25 * remaining)
        excess = q_vec + q_arc + q_two + q_core - remaining
        if excess > 0:  # shrink core first, then the 2-token share
            cut = min(excess, q_core)
            q_core -= cut
            q_two = max(0, q_two - (excess - cut))

        pools = [(vec, q_vec), (arcs, q_arc), (two, q_two), (core, q_core)]
        for pool, quota in pools:
            taken = 0
            for ch in pool:
                if taken >= quota or len(out) >= n_candidates:
                    break
                taken += int(add(ch))
        for pool, _ in pools:  # unused quota spills over in the same family order
            for ch in pool:
                if len(out) >= n_candidates:
                    break
                add(ch)

    # 5. Fill any remaining budget with random exploratory 1- and 2-token edits
    attempts = 0
    while len(out) < n_candidates and attempts < n_candidates * 4:
        attempts += 1
        ang = float(VECTOR_DELTAS_DEG[int(rng.integers(0, len(VECTOR_DELTAS_DEG)))])
        d = float(round(rng.uniform(2.5, 14.5), 1))
        ts = float(round(rng.uniform(15.0, 120.0), 0))
        sj = float(round(rng.uniform(4.0, 10.0), 1))
        inc = float(JOIN_INTERCEPT_DEG[int(rng.integers(0, len(JOIN_INTERCEPT_DEG)))])
        if rng.random() < 0.5:
            cas = _snap_cas(flight.entry_cas_kt + float(rng.choice(SPEED_DELTAS_KT)))
            add(EditChain(tokens=(Speed(0.0, cas), Vector(ts, ang, d)), join=join(sj, inc)))
        else:
            add(EditChain(tokens=(Vector(ts, ang, d),), join=join(sj, inc)))

    return out[:n_candidates]
