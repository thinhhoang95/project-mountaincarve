"""Quota behaviour of ``generate_candidates`` (motif starvation regression)."""

from __future__ import annotations

import numpy as np
import pytest

from mountaincarve.env import ArrivalFlight
from mountaincarve.inner.candidates import generate_candidates
from mountaincarve.inner.grammar import Arc, EditChain, Speed, StabilizedJoin, Vector

FLIGHT = ArrivalFlight("A", "NW", 0.0, -25.0, -15.0, 8000.0, 240.0, "M")


class FakeArchive:
    def __init__(self, n: int) -> None:
        self.chains = [
            EditChain(
                tokens=(Speed(0.0, 200.0 + 0.5 * i),),
                join=StabilizedJoin(s_join_nm=5.0 + 0.1 * i, intercept_deg=30.0),
            )
            for i in range(n)
        ]

    def query(self, entry_fix: str, delay_s: float, limit: int = 8) -> list[EditChain]:
        return self.chains[:limit]


def _n_vec(chains: list[EditChain]) -> int:
    return sum(any(isinstance(t, Vector) for t in c.tokens) for c in chains)


def _n_arc(chains: list[EditChain]) -> int:
    return sum(any(isinstance(t, Arc) for t in c.tokens) for c in chains)


def test_warm_archive_does_not_starve_vector_and_arc() -> None:
    out = generate_candidates(
        FLIGHT, 90.0, motif_archive=FakeArchive(18), n_candidates=36, rng=np.random.default_rng(1)
    )
    assert _n_vec(out) >= 4
    assert _n_arc(out) >= 2


@pytest.mark.parametrize("expanded", [False, True])
@pytest.mark.parametrize("warm", [False, True])
@pytest.mark.parametrize("dt", [10.0, 45.0, 90.0])
@pytest.mark.parametrize("n", [24, 36, 40, 64])
def test_quota_invariants(n: int, dt: float, warm: bool, expanded: bool) -> None:
    arch = FakeArchive(n) if warm else None

    def run() -> list[EditChain]:
        return generate_candidates(
            FLIGHT, dt, motif_archive=arch, n_candidates=n, expanded=expanded,
            rng=np.random.default_rng(3),
        )

    out = run()
    assert out == run()
    assert len(out) == len(set(out)) <= n
    assert EditChain() in out
    assert _n_vec(out) >= 4 and _n_arc(out) >= 2
    if arch is not None:
        motifs = [c for c in out if c in set(arch.chains)]
        assert len(motifs) <= n // 2
        assert out[: len(motifs)] == motifs
    else:
        assert len(out) == n


@pytest.mark.parametrize("n", [1, 2, 3, 5, 8])
def test_nominal_always_present_at_small_budgets(n: int) -> None:
    out = generate_candidates(FLIGHT, 60.0, motif_archive=FakeArchive(50), n_candidates=n)
    assert EditChain() in out
    assert len(out) <= n
