"""Observer hooks for the Phase 1 outer loop (live monitoring, plan §4.1).

``run_phase1(..., observer=...)`` calls these hooks; the default ``Phase1Observer``
does nothing, so the loop has no monitoring cost unless one is passed. Hooks
must not mutate their arguments. ``mountaincarve.monitor.RunRecorder`` is the
on-disk implementation read by the dashboard.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING, Any

import numpy as np
from numpy.typing import NDArray

if TYPE_CHECKING:
    from mountaincarve.env import ArrivalWave, TmaEnvironment
    from mountaincarve.inner.sequencer import SequencerConfig, WaveSolution
    from mountaincarve.outer.schedule import AnnealStep, Phase1Config


class Phase1Observer:
    """No-op base class; override the hooks you need."""

    def on_run_start(
        self,
        waves: Sequence[ArrivalWave],
        env: TmaEnvironment,
        config: Phase1Config,
        seq_config: SequencerConfig,
        schedule: Sequence[AnnealStep],
    ) -> None:
        """Before the first iteration; ``schedule`` is the planned Stage 1 schedule."""

    def on_iteration_start(
        self,
        iteration: int,
        stage: str,
        params: Mapping[str, float],
        weights: NDArray[np.float64] | None,
        wave_ids: Sequence[str],
    ) -> None:
        """Before an iteration's wave solves. ``weights`` are the per-cell prices ``w_k``
        every wave in this iteration is solved against (``None`` = zero toll)."""

    def on_wave_solved(
        self,
        iteration: int,
        stage: str,
        wave: ArrivalWave,
        solution: WaveSolution,
        *,
        accepted: bool,
    ) -> None:
        """After each ``solve_wave``; ``accepted`` = the solution became the wave's incumbent."""

    def on_iteration_end(
        self,
        record: Any,
        rho: NDArray[np.float64],
        weights: NDArray[np.float64] | None,
        solutions: Mapping[str, WaveSolution],
    ) -> None:
        """After an iteration. ``record`` is its ``IterationRecord``; ``rho`` the occupancy
        after the update; ``solutions`` the current per-wave incumbents (or last attempts)."""

    def on_run_end(self, result: Any) -> None:
        """With the ``Phase1Result``."""
