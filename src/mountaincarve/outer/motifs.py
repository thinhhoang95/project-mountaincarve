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

    @property
    def mean_cost(self) -> float:
        return self.total_cost / max(1, self.uses)

    @property
    def priority(self) -> float:
        # Higher frequency + lower mean cost -> higher priority
        return self.uses / (1.0 + max(0.0, self.mean_cost) / 1_000.0)


class MotifArchive:
    """Per-``(entry_fix, delay_bucket_30s)`` archive of top-N feasible edit chains."""

    def __init__(self, max_per_bucket: int = 8) -> None:
        self.max_per_bucket = max_per_bucket
        self._buckets: dict[tuple[str, int], dict[EditChain, _MotifStats]] = {}

    def record(
        self,
        entry_fix: str,
        delay_s: float,
        chain: EditChain,
        cost: float,
        *,
        iteration: int = 0,
    ) -> None:
        key = (entry_fix, delay_bucket_30s(delay_s))
        bucket = self._buckets.setdefault(key, {})
        stats = bucket.get(chain)
        if stats is None:
            stats = _MotifStats(chain=chain)
            bucket[chain] = stats
        stats.uses += 1
        stats.total_cost += cost
        stats.last_iter = iteration
        if len(bucket) > self.max_per_bucket * 2:
            self._trim_bucket(key)

    def _trim_bucket(self, key: tuple[str, int]) -> None:
        bucket = self._buckets[key]
        ranked = sorted(bucket.values(), key=lambda s: (-s.priority, s.mean_cost))
        self._buckets[key] = {s.chain: s for s in ranked[: self.max_per_bucket]}

    def query(self, entry_fix: str, delay_s: float, limit: int = 8) -> list[EditChain]:
        key = (entry_fix, delay_bucket_30s(delay_s))
        bucket = self._buckets.get(key)
        if not bucket:
            return []
        ranked = sorted(bucket.values(), key=lambda s: (-s.priority, s.mean_cost))
        return [s.chain for s in ranked[: min(limit, self.max_per_bucket)]]

    def prune(self, *, current_iter: int = 0, max_stale_iters: int = 8) -> None:
        """Trim every bucket to ``max_per_bucket`` and drop stale single-use motifs."""
        for key in list(self._buckets.keys()):
            bucket = self._buckets[key]
            kept = {
                ch: st
                for ch, st in bucket.items()
                if st.uses > 1 or (current_iter - st.last_iter) <= max_stale_iters
            }
            if not kept:
                del self._buckets[key]
            else:
                self._buckets[key] = kept
                self._trim_bucket(key)

    def size(self) -> int:
        return sum(len(b) for b in self._buckets.values())
