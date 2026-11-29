"""Locate and import the strangetide nanobind extension.

strangetide is a CMake project (D:/project-strangetide) whose build stages an
importable package in ``build/<preset>/python``. ``scripts/link_strangetide.py``
writes a ``strangetide.pth`` into this env's site-packages pointing at that
folder, so rebuilding strangetide is picked up without reinstalling anything.

Environment overrides:

- ``STRANGETIDE_SOURCE_DIR``: the strangetide checkout (default: sibling
  ``../project-strangetide`` of this repository).
- ``STRANGETIDE_PYTHON_DIR``: the staged package folder (default:
  ``<source>/build/gcc-release/python``).
"""

from __future__ import annotations

import os
from pathlib import Path
from types import ModuleType

_REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_PRESET = "gcc-release"


def strangetide_source_dir() -> Path:
    """The strangetide checkout (scenarios, aircraft data, AIRAC live there)."""
    env = os.environ.get("STRANGETIDE_SOURCE_DIR")
    return Path(env) if env else _REPO_ROOT.parent / "project-strangetide"


def strangetide_python_dir() -> Path:
    """The staged ``strangetide`` package folder produced by the CMake build."""
    env = os.environ.get("STRANGETIDE_PYTHON_DIR")
    if env:
        return Path(env)
    return strangetide_source_dir() / "build" / DEFAULT_PRESET / "python"


def load_strangetide() -> ModuleType:
    """Import strangetide, with an actionable message when it is not linked/built."""
    try:
        import strangetide
    except ImportError as exc:
        staged = strangetide_python_dir()
        raise ImportError(
            "strangetide is not importable. Build it with STRANGETIDE_BUILD_PYTHON=ON "
            f"(expected staged package in {staged}) and run "
            "`uv run python scripts/link_strangetide.py`."
        ) from exc
    return strangetide
