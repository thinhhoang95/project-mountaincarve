"""``python -m mountaincarve.monitor [--root output] [--port 8765] [--host 127.0.0.1]``."""

from __future__ import annotations

import argparse
from pathlib import Path

from mountaincarve.monitor.server import serve


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="Serve the mountaincarve monitoring dashboard.")
    ap.add_argument("--root", type=Path, default=Path("output"), help="directory scanned for runs")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8765)
    args = ap.parse_args(argv)
    serve(args.root, args.host, args.port)


if __name__ == "__main__":
    main()
