"""Candidate edit-chain generator (50% Motif Archive + 50% exploratory, plan §3.3, §5)."""

from __future__ import annotations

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
    """Generate ``M`` candidate ``EditChain``s roughly targeting ``dt_req_s`` delay.

    First half recycles motifs from ``motif_archive`` for ``(entry_fix, delay_bucket)``;
    second half enumerates/samples fresh ``SPEED``, ``VECTOR``, and ``ARC`` edits.
    """
    if rng is None:
        rng = np.random.default_rng(0)

    seen: set[EditChain] = set()
    out: list[EditChain] = []

    def add(ch: EditChain) -> None:
        if ch not in seen:
            seen.add(ch)
            out.append(ch)

    # 1. Recycled motifs first (up to 50% of budget)
    if motif_archive is not None:
        half = max(8, n_candidates // 2)
        for ch in motif_archive.query(flight.entry_fix, dt_req_s, limit=half):
            add(ch)
        # Also pull neighboring delay buckets for smooth coverage
        if len(out) < half:
            for offset in (-30.0, 30.0):
                for ch in motif_archive.query(flight.entry_fix, dt_req_s + offset, limit=4):
                    if len(out) >= half:
                        break
                    add(ch)

    # 2. Always include nominal, extended-downwind joins, and clean 1-token SPEED edits
    add(EditChain())
    for sj in (6.0, 9.0, 12.0, 16.0, 20.0) if (dt_req_s > 40.0 or expanded) else (6.0, 9.0):
        add(EditChain(join=StabilizedJoin(s_join_nm=sj, intercept_deg=30.0)))
    for d_cas in SPEED_DELTAS_KT:
        cas = _snap_cas(flight.entry_cas_kt + d_cas)
        add(EditChain(tokens=(Speed(0.0, cas),)))
        if d_cas <= -20 and (dt_req_s > 50.0 or expanded):
            for sj in (10.0, 15.0, 20.0):
                add(EditChain(tokens=(Speed(0.0, cas),), join=StabilizedJoin(s_join_nm=sj, intercept_deg=30.0)))

    # 3. Deterministic structured VECTOR & ARC candidates scaled to dt_req_s
    # Rule of thumb: at ~300 kt GS (~0.083 NM/s), 1 NM extra track ~= 12 s delay.
    # For a dogleg of angle delta and leg dist d, extra distance is roughly d * (1 - cos(delta)) * 1.3.
    t_starts = (20.0, 60.0, 110.0) if not expanded else (15.0, 45.0, 85.0, 130.0)
    join_dists = (4.0, 6.0, 8.0) if not expanded else (4.0, 6.0, 8.0, 11.0)

    # Pick leg lengths biased toward dt_req_s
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

    # 1-token VECTOR
    for ang in angles:
        d = dists[int(rng.integers(0, len(dists)))]
        ts = t_starts[int(rng.integers(0, len(t_starts)))]
        sj = join_dists[int(rng.integers(0, len(join_dists)))]
        add(
            EditChain(
                tokens=(Vector(ts, float(ang), float(d)),),
                join=StabilizedJoin(s_join_nm=sj, intercept_deg=30.0),
            )
        )

    # 1-token ARC (constant-radius RF)
    arc_radii = (3.5, 5.0)
    arc_sweeps = (-60.0, -35.0, 35.0, 60.0) if dt_req_s < 80.0 else (-90.0, -60.0, 60.0, 90.0)
    for sw in arc_sweeps:
        rad = arc_radii[int(rng.integers(0, len(arc_radii)))]
        ts = t_starts[int(rng.integers(0, len(t_starts)))]
        add(EditChain(tokens=(Arc(ts, rad, sw),)))

    # 2-token VECTOR + VECTOR (dogleg / trombone extension for large delays > 70 s)
    if dt_req_s > 60.0 or expanded:
        for ang1 in (-90.0, -60.0, 60.0, 90.0):
            for d1 in (10.0, 14.0):
                if len(out) >= n_candidates:
                    break
                # Turn out then parallel/back
                ang2 = -ang1 if abs(ang1) == 90.0 else (-45.0 if ang1 > 0 else 45.0)
                add(
                    EditChain(
                        tokens=(Vector(30.0, ang1, d1), Vector(140.0, ang2, d1)),
                        join=StabilizedJoin(s_join_nm=6.0, intercept_deg=30.0),
                    )
                )

    # 2-token SPEED + VECTOR (high-signal combo for larger delays or speedups)
    slow_cas = _snap_cas(flight.entry_cas_kt - 25.0)
    fast_cas = _snap_cas(flight.entry_cas_kt + 20.0)
    target_cas = slow_cas if dt_req_s > 15.0 else fast_cas
    for ang in (-90, -60, -45, 45, 60, 90):
        for d in (dists[-1], dists[len(dists) // 2]):
            if len(out) >= n_candidates:
                break
            ts = t_starts[int(rng.integers(0, len(t_starts)))]
            sj = join_dists[int(rng.integers(0, len(join_dists)))]
            inc = float(JOIN_INTERCEPT_DEG[int(rng.integers(0, len(JOIN_INTERCEPT_DEG)))])
            add(
                EditChain(
                    tokens=(Speed(0.0, target_cas), Vector(ts, float(ang), float(d))),
                    join=StabilizedJoin(s_join_nm=sj, intercept_deg=inc),
                )
            )

    # Fill any remaining budget with random exploratory 1- and 2-token edits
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
            add(
                EditChain(
                    tokens=(Speed(0.0, cas), Vector(ts, ang, d)),
                    join=StabilizedJoin(s_join_nm=sj, intercept_deg=inc),
                )
            )
        else:
            add(
                EditChain(
                    tokens=(Vector(ts, ang, d),),
                    join=StabilizedJoin(s_join_nm=sj, intercept_deg=inc),
                )
            )

    return out[:n_candidates]
