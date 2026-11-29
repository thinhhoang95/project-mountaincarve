"""Stdlib HTTP server for the monitoring dashboard (no extra dependencies).

Serves the static single-page app and a read-only JSON API over every run under
``root`` (a run is a directory holding a ``manifest.json`` with the monitor schema):

    GET /api/runs                              -> [{id, name, status, updated, ...}]
    GET /api/manifest?run=<id>                 -> manifest.json
    GET /api/events?run=<id>&offset=<bytes>    -> {events: [...], offset, size, mtime}
    GET /api/snapshot?run=<id>&name=<file>     -> snapshots/<file>
"""

from __future__ import annotations

import json
import mimetypes
import re
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from mountaincarve.monitor.recorder import SCHEMA

STATIC_DIR = Path(__file__).parent / "static"
MAX_EVENT_CHUNK = 8 * 1024 * 1024
_SNAP_RE = re.compile(r"^[\w.-]+\.json$")


class RunIndex:
    """Discovers monitored runs under ``root`` (rescanned at most every ``ttl_s``)."""

    def __init__(self, root: Path, ttl_s: float = 3.0) -> None:
        self.root = root.resolve()
        self.ttl_s = ttl_s
        self._t = 0.0
        self._runs: dict[str, Path] = {}

    def _scan(self) -> None:
        runs: dict[str, Path] = {}
        for mf in self.root.rglob("manifest.json"):
            try:
                head = mf.read_text(encoding="utf-8")[:200]
            except OSError:
                continue
            if SCHEMA not in head:
                continue
            rid = mf.parent.relative_to(self.root).as_posix()
            runs[rid] = mf.parent
        self._runs = runs
        self._t = time.time()

    def runs(self) -> dict[str, Path]:
        if time.time() - self._t > self.ttl_s:
            self._scan()
        return self._runs

    def resolve(self, rid: str) -> Path | None:
        d = self.runs().get(rid)
        if d is None:
            self._scan()
            d = self._runs.get(rid)
        return d


def _read_json(path: Path) -> Any:
    for _ in range(5):
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, PermissionError):
            time.sleep(0.05)  # mid-rename on Windows
    return json.loads(path.read_text(encoding="utf-8"))


def read_events(path: Path, offset: int) -> dict[str, Any]:
    """Complete JSON lines after byte ``offset``; ``offset`` in the reply resumes after them."""
    if not path.exists():
        return {"events": [], "offset": 0, "size": 0, "mtime": None}
    st = path.stat()
    size = st.st_size
    if offset > size:  # file was truncated / replaced: restart
        offset = 0
    with path.open("rb") as fh:
        fh.seek(offset)
        chunk = fh.read(MAX_EVENT_CHUNK)
    end = chunk.rfind(b"\n")
    if end < 0:
        return {"events": [], "offset": offset, "size": size, "mtime": st.st_mtime}
    events = []
    for line in chunk[: end + 1].splitlines():
        if line.strip():
            try:
                events.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return {"events": events, "offset": offset + end + 1, "size": size, "mtime": st.st_mtime}


def run_summary(rid: str, d: Path) -> dict[str, Any]:
    try:
        m = _read_json(d / "manifest.json")
    except Exception:  # noqa: BLE001
        return {"id": rid, "name": rid, "status": "unreadable"}
    ev = d / "events.jsonl"
    return {
        "id": rid,
        "name": m.get("name", rid),
        "status": m.get("status"),
        "created": m.get("created"),
        "updated": m.get("updated"),
        "n_snapshots": len(m.get("snapshots", [])),
        "events_mtime": ev.stat().st_mtime if ev.exists() else None,
    }


def make_handler(index: RunIndex) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        server_version = "mountaincarve-monitor/1"

        def log_message(self, fmt: str, *args: Any) -> None:  # quiet polling
            pass

        def _send(self, code: int, body: bytes, ctype: str) -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, obj: Any, code: int = 200) -> None:
            self._send(code, json.dumps(obj, separators=(",", ":")).encode(), "application/json")

        def _err(self, code: int, msg: str) -> None:
            self._json({"error": msg}, code)

        def do_GET(self) -> None:  # noqa: N802
            u = urlparse(self.path)
            q = {k: v[0] for k, v in parse_qs(u.query).items()}
            try:
                if u.path.startswith("/api/"):
                    self._api(u.path[5:], q)
                else:
                    self._static(u.path)
            except BrokenPipeError:
                pass
            except Exception as exc:  # noqa: BLE001
                self._err(500, repr(exc))

        def _run_dir(self, q: dict[str, str]) -> Path | None:
            rid = q.get("run", "")
            d = index.resolve(rid)
            if d is None:
                self._err(404, f"unknown run {rid!r}")
            return d

        def _api(self, route: str, q: dict[str, str]) -> None:
            if route == "runs":
                runs = [run_summary(rid, d) for rid, d in index.runs().items()]
                runs.sort(key=lambda r: r.get("created") or "", reverse=True)
                self._json({"root": str(index.root), "now": time.time(), "runs": runs})
                return
            d = self._run_dir(q)
            if d is None:
                return
            if route == "manifest":
                self._json(_read_json(d / "manifest.json"))
            elif route == "events":
                out = read_events(d / "events.jsonl", int(q.get("offset", "0") or 0))
                out["now"] = time.time()
                self._json(out)
            elif route == "snapshot":
                name = q.get("name", "")
                p = d / "snapshots" / name
                if not _SNAP_RE.match(name) or not p.is_file():
                    self._err(404, f"no snapshot {name!r}")
                    return
                self._send(200, p.read_bytes(), "application/json")
            else:
                self._err(404, f"unknown route {route!r}")

        def _static(self, path: str) -> None:
            rel = "index.html" if path in ("", "/") else path.lstrip("/")
            p = (STATIC_DIR / rel).resolve()
            if STATIC_DIR.resolve() not in p.parents or not p.is_file():
                self._send(HTTPStatus.NOT_FOUND, b"not found", "text/plain")
                return
            ctype = mimetypes.guess_type(p.name)[0] or "application/octet-stream"
            if ctype.startswith("text/") or ctype.endswith("javascript"):
                ctype += "; charset=utf-8"
            self._send(200, p.read_bytes(), ctype)

    return Handler


def serve(root: Path, host: str = "127.0.0.1", port: int = 8765) -> None:
    index = RunIndex(root)
    httpd = ThreadingHTTPServer((host, port), make_handler(index))
    httpd.daemon_threads = True
    print(f"mountaincarve monitor: http://{host}:{port}/  (runs under {index.root})", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
