"""Candidate edit-chain generator (<=50% Motif Archive + quota'd exploratory, plan §3.3, §5)."""

from __future__ import annotations

import math
from dataclasses import replace
from typing import Protocol

import numpy as np

from mountaincarve.env import ArrivalFlight
from mountaincarve.inner.grammar import MAX_OFFSET_NM, Arc, Dogleg, EditChain, Speed, StabilizedJoin, Vector
from mountaincarve.inner.simulator import approach_axis, min_turn_radius_nm


class MotifLookup(Protocol):
    """Protocol satisfied by ``outer.motifs.MotifArchive``."""

    def query(self, entry_fix: str, delay_s: float, limit: int = 8) -> list[EditChain]: ...


def _offset_for_delay(length: float, fraction: float, extra_nm: float) -> float:
    """Height of the ellipse with foci at the chord ends and major axis L + extra."""
    a = (length + extra_nm) / 2
    if a <= 0:
        return 0.0
    b = math.sqrt(max(0.0, a*a - (length/2)**2))
    return b * math.sqrt(max(0.0, 1 - ((fraction-0.5)*length/a)**2))


def generate_candidates(
    flight: ArrivalFlight,
    dt_req_s: float,
    *,
    motif_archive: MotifLookup | None = None,
    rng: np.random.Generator | None = None,
    n_candidates: int = 40,
    expanded: bool = False,
    guided: tuple[EditChain, ...] = (),
    incumbent: EditChain | None = None,
    trust_nm: float = MAX_OFFSET_NM,
) -> list[EditChain]:
    """Stratified sampling of structural offsets, speeds and timed lateral edits."""
    if n_candidates < 1:
        return []
    rng = rng if rng is not None else np.random.default_rng(0)
    out = {}
    motif_quota = n_candidates // 4
    if motif_archive is not None and motif_quota:
        for ch in motif_archive.query(flight.entry_fix, dt_req_s, limit=motif_quota):
            out[ch] = None
            if len(out) == motif_quota:
                break
    out[EditChain()] = None
    axis = approach_axis(flight)
    gs = flight.entry_cas_kt * 1.12 / 3600
    extra = max(0.0, dt_req_s) * gs
    radius = min_turn_radius_nm(flight.entry_cas_kt, flight.entry_alt_ft)
    # Preserve a share of each tactical family even when the archive is warm.
    fresh = n_candidates - len(out)
    for i in range(min(fresh, max(4, fresh // 6))):
        sign = (-1, 1)[i % 2]
        span = rng.uniform(2, 15)
        delta = rng.uniform(10, 90)
        start = rng.uniform(0, 0.7) * axis.length / gs
        out[EditChain(tokens=(Vector(start, sign*delta, span),))] = None
    for i in range(min(n_candidates-len(out), max(2, fresh // 10))):
        start = rng.uniform(0, 0.6) * axis.length / gs
        out[EditChain(tokens=(Arc(start, radius*rng.uniform(1, 2), (-1,1)[i%2]*rng.uniform(10,95)),))] = None
    for cas in (195.0, 250.0, 290.0):
        if len(out) < n_candidates:
            out[EditChain(tokens=(Speed(0, cas),))] = None

    # Path and incumbent families share the structural budget with fresh sampling.
    anchors = [ch for ch in (incumbent, *out) if ch is not None and ch.structural]
    for ch in guided[:max(1, fresh // 4)]:
        if len(out) < n_candidates:
            out[ch] = None
    if trust_nm < MAX_OFFSET_NM and len(out) < n_candidates:
        for i in range(min(n_candidates-len(out), max(2, fresh // 4))):
            parent = anchors[i % len(anchors)] if anchors else (incumbent or EditChain())
            points = list(parent.structural or (Dogleg(rng.uniform(.15,.85), 0),))
            j = i % len(points)
            pt = points[j]
            s_min = points[j-1].s if j else 0
            s_max = points[j+1].s if j+1 < len(points) else 1
            s_new = pt.s + rng.uniform(-trust_nm, trust_nm) / max(axis.length, 1)
            s_new = min((pt.s+s_max)/2, max((s_min+pt.s)/2, s_new))
            d_new = np.clip(pt.d_nm + rng.uniform(-trust_nm,trust_nm), -MAX_OFFSET_NM, MAX_OFFSET_NM)
            points[j] = Dogleg(s_new, float(d_new))
            out[replace(parent, structural=tuple(points))] = None

    pair = 0
    while len(out) < n_candidates:
        s = rng.uniform(0.15, 0.85)
        delay_offset = _offset_for_delay(axis.length, s, extra)
        # Bracket the geometric target on both sides. The tangent turns can
        # remove or add length and a late slot may require both CAS and path stretch.
        if pair % 3 == 0 and extra > 0:
            d = min(MAX_OFFSET_NM, delay_offset * rng.uniform(0.85, 1.2))
        elif pair % 3 == 1:
            d = MAX_OFFSET_NM * rng.random()**2
        else:
            d = rng.uniform(0, MAX_OFFSET_NM)
        tokens = (Speed(0, rng.uniform(190, flight.entry_cas_kt)),) if pair % 3 == 2 else ()
        # The legal stabilized final may be extended in proportion to the
        # requested track miles, including when a 25 NM offset alone is insufficient.
        extension = rng.uniform(0, max(radius, extra)) if pair % 2 or expanded else 0
        join = StabilizedJoin(4 + extension)
        second = rng.uniform(s, 0.97) if pair % 4 == 3 else None
        ratio = rng.uniform(-1, 1)
        for sign in (-1, 1):
            points = (Dogleg(s, sign*d),)
            if second is not None:
                points += (Dogleg(second, sign*d*ratio),)
            out[EditChain(tokens=tokens, join=join, structural=points)] = None
        pair += 1
    return list(out)[:n_candidates]
