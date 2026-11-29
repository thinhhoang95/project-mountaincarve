from __future__ import annotations

import pytest

from mountaincarve._strangetide import load_strangetide, strangetide_source_dir


@pytest.mark.strangetide
def test_import_and_simulate_partial_descent() -> None:
    st = load_strangetide()
    scenario = strangetide_source_dir() / "data" / "scenarios" / "partial_descent.json"
    if not scenario.is_file():
        pytest.skip(f"missing {scenario}")
    traj = st.simulate(st.load_scenario(str(scenario)))
    assert len(traj.t) > 10
    assert traj.t[-1] > traj.t[0]
