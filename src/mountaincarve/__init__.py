"""mountaincarve: emergent TMA arrival procedure design.

Two-phase bilevel pipeline (docs/plans/1128_elaborted_implementation_for_tma_design.md):

- Phase 1 (``outer``): trail-formation Majorization-Minimization of a concave
  airspace-usage penalty over a bank of arrival waves, each wave solved by the
  chart-neutral beam sequencer (``inner``).
- Phase 2 (``chart``): transition-preserving extraction of a TF/RF chart and a
  chart-bound sequencer, with optional derivative-free geometry polish.

Trajectories are verified with the strangetide C++ simulator
(``mountaincarve._strangetide.load_strangetide``).
"""

__version__ = "0.1.0"
