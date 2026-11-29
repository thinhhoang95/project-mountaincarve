"""Outer loop: Phase 1 airspace-field evolution (plan sections 4.1, 5).

Contains the annealing schedule and configuration (``schedule``), the motif archive
(``motifs``), and ``run_phase1`` (``phase1``): annealed exploration followed by a
fixed-objective MM stage on the frozen set of waves that have a feasible solution (possibly a
subset of the bank; see ``Phase1Result.mm_status``). See docs/src/outer/README.md.
"""
