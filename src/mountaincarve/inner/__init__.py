"""Inner loop: per-wave chart-neutral sequencer (plan §3).

Implemented:

- ``grammar``: SPEED / VECTOR / ARC edit tokens, edit chains, stabilized FAF join.
- ``cps``: constrained position shifting (eligibility + deadlines) and the
  beam-state target slot time at the FAF.

Planned (see docs/src/README.md): Stage 1 kinematic pre-screen, Stage 2
strangetide 4D verification with tiered widening, priority-ordered beam search,
1-opt refinement.
"""
