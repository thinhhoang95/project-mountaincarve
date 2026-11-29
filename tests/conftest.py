from __future__ import annotations

import importlib.util

import pytest


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    if importlib.util.find_spec("strangetide") is not None:
        return
    skip = pytest.mark.skip(reason="strangetide not linked (run scripts/link_strangetide.py)")
    for item in items:
        if "strangetide" in item.keywords:
            item.add_marker(skip)
