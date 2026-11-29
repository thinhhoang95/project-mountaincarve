# Experiment 4: Extraction-failure diagnostic (plan section 6 M1)

Waves the free sequencer serves but the extracted chart does not serve chart-only (turn_in_node, entry_capture_nm=12, no fallback). For each: the failure cause, whether the UNPRUNED chart (`replay_prune=False`) serves it, which single pruned branch restores it, and whether entry capture is the cause (replay on the extracted chart with entry_capture_nm=15).

**No such wave.** Every wave the free sequencer serves is also served chart-only by the extracted chart, so the diagnostic has nothing to explain.

(Free-served waves: 4; extracted-chart-served waves: 5.) Waves the extracted chart serves chart-only but the free single solve does not: `burst_02_KDFW_18R_w020_burst`. The chart is built from Phase 1 trajectories, which come from a larger search than one free solve, so it can serve waves the free solve misses.
