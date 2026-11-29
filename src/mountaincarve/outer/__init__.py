"""Outer loop: Phase 1 airspace-field evolution (plan §4.1, §5).

Planned (see docs/src/README.md):

- Stage 1 annealed exploration: blurred tolls, mini-batch parallel wave solves,
  EMA footprint damping, homotopy on ``(sigma, lam, alpha, eps, B)``.
- Stage 2 fixed-objective MM: frozen bank/grid/G/params, exact touching weights
  from accepted occupancy, incumbent retained, surrogate-descent acceptance
  (``mountaincarve.penalty.mm_accept``).
- Motif archive keyed by ``(entry_fix, delay_bucket_30s)``.
"""
