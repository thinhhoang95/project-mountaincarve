"""Motif archive: staleness eviction, recency-weighted priority, deterministic ranking."""

from __future__ import annotations

from mountaincarve.inner.grammar import EditChain, Vector
from mountaincarve.outer.motifs import MotifArchive


def _chain(d: float) -> EditChain:
    return EditChain(tokens=(Vector(0.0, 20.0, d),))


def test_prune_evicts_stale_multi_use_motifs() -> None:
    arch = MotifArchive(max_per_bucket=8)
    for _ in range(5):  # early zero-toll dogleg used many times
        arch.record("A", 0.0, _chain(3.0), 100.0, iteration=0)
    arch.record("A", 0.0, _chain(4.0), 100.0, iteration=20)
    arch.prune(current_iter=20, max_stale_iters=8)
    assert arch.query("A", 0.0) == [_chain(4.0)]
    assert arch.size() == 1


def test_recent_use_outranks_old_heavy_use() -> None:
    arch = MotifArchive(max_per_bucket=8, decay=0.5)
    for _ in range(6):
        arch.record("A", 0.0, _chain(3.0), 100.0, iteration=0)
    for _ in range(2):
        arch.record("A", 0.0, _chain(4.0), 100.0, iteration=6)
    # old: 6 * 0.5**6 ~ 0.09 ; recent: 2
    assert arch.query("A", 0.0)[0] == _chain(4.0)


def test_query_is_deterministic_under_insertion_order() -> None:
    chains = [_chain(2.0 + i) for i in range(5)]
    a, b = MotifArchive(), MotifArchive()
    for c in chains:
        a.record("A", 0.0, c, 50.0, iteration=1)
    for c in reversed(chains):
        b.record("A", 0.0, c, 50.0, iteration=1)
    assert a.query("A", 0.0) == b.query("A", 0.0)


def test_trim_keeps_best_per_bucket() -> None:
    arch = MotifArchive(max_per_bucket=2)
    arch.record("A", 0.0, _chain(3.0), 10.0, iteration=0)
    arch.record("A", 0.0, _chain(3.0), 10.0, iteration=0)
    for i in range(10):
        arch.record("A", 0.0, _chain(5.0 + i), 10.0, iteration=0)
    arch.prune(current_iter=0)
    assert arch.size() <= 2
    assert _chain(3.0) in arch.query("A", 0.0)
