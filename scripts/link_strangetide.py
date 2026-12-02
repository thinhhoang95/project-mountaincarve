"""Point this env at the staged strangetide package via a .pth file.

Usage (from the repo root):

    uv run python scripts/link_strangetide.py   # default: ../project-strangetide, gcc-release
    uv run python scripts/link_strangetide.py --preset windows-release
    uv run python scripts/link_strangetide.py --dir D:/some/build/python
    uv run python scripts/link_strangetide.py --unlink

The .pth survives `uv sync` (uv only removes packages it tracks by dist-info).
"""

from __future__ import annotations

import argparse
import sys
import sysconfig
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
PTH_NAME = "strangetide.pth"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument(
        "--source",
        type=Path,
        default=REPO_ROOT.parent / "project-strangetide",
        help="strangetide checkout (default: sibling project-strangetide)",
    )
    ap.add_argument("--preset", default="gcc-release", help="CMake build preset folder name")
    ap.add_argument("--dir", type=Path, help="staged package folder (overrides --source/--preset)")
    ap.add_argument("--unlink", action="store_true", help="remove the .pth and exit")
    args = ap.parse_args()

    pth = Path(sysconfig.get_paths()["purelib"]) / PTH_NAME
    if args.unlink:
        pth.unlink(missing_ok=True)
        print(f"removed {pth}")
        return 0

    staged = (args.dir or args.source / "build" / args.preset / "python").resolve()
    if not (staged / "strangetide" / "__init__.py").is_file():
        print(
            f"error: no staged strangetide package in {staged}\n"
            "build strangetide with -DSTRANGETIDE_BUILD_PYTHON=ON first",
            file=sys.stderr,
        )
        return 1
    # EXT_SUFFIX is the platform's own extension name for this interpreter, e.g.
    # ".cp313-win_amd64.pyd" (Windows) or ".cpython-313-darwin.so" (macOS).
    core = "_core" + sysconfig.get_config_var("EXT_SUFFIX")
    if not (staged / "strangetide" / core).is_file():
        print(
            f"warning: no {core} extension in {staged / 'strangetide'}; "
            "it was built for a different Python",
            file=sys.stderr,
        )

    pth.write_text(f"{staged}\n", encoding="utf-8")
    print(f"wrote {pth} -> {staged}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
