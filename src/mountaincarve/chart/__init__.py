"""Phase 2: discrete chart extraction and chart-bound sequencing (plan §4.2).

Planned (see docs/src/README.md):

- Transition-preserving graph extraction from ordered 3D cell transitions,
  replay-gated pruning of rare branches, RDP + arc fitting into strangetide
  ``TF`` / ``RF`` legs.
- Chart-bound sequencer on on-chart levers ``(branch_id, turn_in, cas)`` with the
  turn-in mode (``turn_in_node`` vs ``turn_in_distance``) declared per run.
- Optional CMA-ES / Powell polish of the 6-15 extracted geometry parameters
  (``pip install mountaincarve[polish]``).
"""
