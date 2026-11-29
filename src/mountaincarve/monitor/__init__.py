"""Live monitoring for Phase 1 / Phase 2 runs: on-disk recorder + local web dashboard.

Record: ``run_phase1(..., observer=RunRecorder(run_dir, sim=sim))``.
View:   ``uv run python -m mountaincarve.monitor --root output``.
"""

from mountaincarve.monitor.recorder import RunRecorder

__all__ = ["RunRecorder"]
