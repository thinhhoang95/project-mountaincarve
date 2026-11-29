"""Motif archive for edit-chain recycling across waves and outer iterations (plan §4.1, §5)."""

from __future__ import annotations

from dataclasses import dataclass

from mountaincarve.inner.grammar import EditChain


def delay_bucket_30s(delay_s: float) -> int:
    """Quantize required delay (s) into 30-second buckets."""
    return int(round(max(0.0, delay_s) / 30.0)) * 30


@dataclass
class _MotifStats:
    chain: EditChain
    uses: int = 0
    total_cost: float = 0.0
    last_iter: int = 0
    score: float = 0.0  # recency-weighted use count, valid as of ``last_iter``

    @property
    def mean_cost(self) -> float:
        return self.total_cost / max(1, self.uses)

    def priority(self, now: int, decay: float) -> float:
        """Recency-weighted use / (1 + mean cost scale); recent corridors outrank stale ones."""
        age = max(0, now - self.last_iter)
        return self.score * decay**age / (1.0 + max(0.0, self.mean_cost) / 1_000.0)


class MotifArchive:
    """Per-``(entry_fix, delay_bucket_30s)`` archive of top-N feasible edit chains."""

    def __init__(self, max_per_bucket: int = 8, decay: float = 0.8) -> None:
        self.max_per_bucket = max_per_bucket
        self.decay = decay
        self._now = 0  # latest outer iteration seen by ``record``/``prune``
        self._buckets: dict[tuple[str, int], dict[EditChain, _MotifStats]] = {}

    def _rank_key(self, s: _MotifStats) -> tuple[float, float, str]:
        # Deterministic: priority desc, mean cost asc, then chain repr as a stable tie-break.
        return (-s.priority(self._now, self.decay), s.mean_cost, repr(s.chain))

    def record(
        self,
        entry_fix: str,
        delay_s: float,
        chain: EditChain,
        cost: float,
        *,
        iteration: int = 0,
    ) -> None:
        self._now = max(self._now, iteration)
        key = (entry_fix, delay_bucket_30s(delay_s))
        bucket = self._buckets.setdefault(key, {})
        stats = bucket.get(chain)
        if stats is None:
            stats = _MotifStats(chain=chain, last_iter=iteration)
            bucket[chain] = stats
        # decay the stored score to ``iteration`` before adding this use
        stats.score = stats.score * self.decay ** max(0, iteration - stats.last_iter) + 1.0
        stats.uses += 1
        stats.total_cost += cost
        stats.last_iter = max(stats.last_iter, iteration)
        if len(bucket) > self.max_per_bucket * 2:
            self._trim_bucket(key)

    def _trim_bucket(self, key: tuple[str, int]) -> None:
        bucket = self._buckets[key]
        ranked = sorted(bucket.values(), key=self._rank_key)
        self._buckets[key] = {s.chain: s for s in ranked[: self.max_per_bucket]}

    def query(self, entry_fix: str, delay_s: float, limit: int = 8) -> list[EditChain]:
        key = (entry_fix, delay_bucket_30s(delay_s))
        bucket = self._buckets.get(key)
        if not bucket:
            return []
        ranked = sorted(bucket.values(), key=self._rank_key)
        return [s.chain for s in ranked[: min(limit, self.max_per_bucket)]]

    def prune(self, *, current_iter: int = 0, max_stale_iters: int = 8) -> None:
        """Evict motifs unused for more than ``max_stale_iters`` (regardless of use count)
        and trim every bucket to ``max_per_bucket``."""
        self._now = max(self._now, current_iter)
        for key in list(self._buckets.keys()):
            bucket = self._buckets[key]
            kept = {
                ch: st
                for ch, st in bucket.items()
                if (self._now - st.last_iter) <= max_stale_iters
            }
            if not kept:
                del self._buckets[key]
            else:
                self._buckets[key] = kept
                self._trim_bucket(key)

    def size(self) -> int:
        return sum(len(b) for b in self._buckets.values())
