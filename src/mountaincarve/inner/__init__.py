"""Inner loop: per-wave chart-neutral sequencer (plan section 3).

Contains the edit grammar (``grammar``), constrained position shifting (``cps``), candidate
generation (``candidates``), the Stage 1 kinematic pre-screen and its calibration
(``prescreen``), the Strangetide adapter and edit compiler (``simulator``), and the CPS beam
sequencer with tiered widening and 1-opt refinement (``sequencer``). See docs/src/inner/README.md.
"""
