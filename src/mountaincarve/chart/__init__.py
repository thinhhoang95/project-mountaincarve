"""Phase 2: chart extraction and chart-bound sequencing (plan section 4.2).

Contains transition-graph chart extraction with replay-gated pruning (``extract``), a geometry
validator (``validate``), the chart-bound sequencer with ``turn_in_node`` / ``turn_in_distance``
modes and a hand-designed baseline chart (``sequencer``), and a coordinate polish of TF waypoints
(``polish``). See docs/src/chart/README.md.
"""
