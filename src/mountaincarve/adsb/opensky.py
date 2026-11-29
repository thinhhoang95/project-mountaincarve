"""OpenSky Network historical database access over Trino (pure Python, no Java CLI).

Credentials are never in source. :meth:`Credentials.discover` takes the first of:

1. ``OPENSKY_USERNAME`` / ``OPENSKY_PASSWORD`` environment variables (both set);
2. the INI file named by ``$OPENSKY_CONF``;
3. ``opensky.conf`` in the current directory, then in the repository root
   (gitignored), with::

       [opensky]
       username = ...
       password = ...

The account needs Trino access (https://opensky-network.org/data/trino).

A short-lived JWT is fetched from OpenSky's Keycloak with the password grant and
refreshed shortly before it expires. Transient failures are retried with backoff.
"""

from __future__ import annotations

import configparser
import logging
import os
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

import requests

log = logging.getLogger(__name__)

TOKEN_URL = (
    "https://auth.opensky-network.org/auth/realms/opensky-network/protocol/openid-connect/token"
)
TRINO_HOST = "trino.opensky-network.org"
TRINO_CATALOG = "minio"
TRINO_SCHEMA = "osky"


class QueryRunner(Protocol):
    """Anything that runs SQL and returns ``(column_names, rows)``. Tests inject fakes."""

    def run(self, sql: str) -> tuple[list[str], Sequence[Sequence[Any]]]: ...


class OpenSkyAuthError(RuntimeError):
    pass


CONF_NAME = "opensky.conf"
CONF_ENV = "OPENSKY_CONF"
# src/mountaincarve/adsb/opensky.py -> repository root (editable install)
_REPO_ROOT = Path(__file__).resolve().parents[3]


def conf_candidates() -> list[Path]:
    """Config files tried, in order, after the environment variables."""
    paths = []
    if os.environ.get(CONF_ENV):
        paths.append(Path(os.environ[CONF_ENV]).expanduser())
    paths.append(Path.cwd() / CONF_NAME)
    if (_REPO_ROOT / "pyproject.toml").exists():
        paths.append(_REPO_ROOT / CONF_NAME)
    return paths


def _unquote(value: str) -> str:
    """Strip whitespace and one pair of matching surrounding quotes (``"x"`` or ``'x'``)."""
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        return value[1:-1]
    return value


@dataclass(frozen=True)
class Credentials:
    username: str
    password: str
    source: str = field(default="", compare=False)

    def __repr__(self) -> str:  # never print the password
        return f"Credentials(username={self.username!r}, source={self.source!r})"

    @classmethod
    def from_env(cls) -> Credentials | None:
        user = os.environ.get("OPENSKY_USERNAME", "").strip()
        password = os.environ.get("OPENSKY_PASSWORD", "")
        return cls(user, password, "environment") if user and password else None

    @classmethod
    def from_conf(cls, path: Path) -> Credentials:
        parser = configparser.ConfigParser(interpolation=None)
        parser.read(path, encoding="utf-8")
        user = _unquote(parser.get("opensky", "username", fallback=""))
        password = _unquote(parser.get("opensky", "password", fallback=""))
        if not user or not password:
            raise OpenSkyAuthError(f"{path} needs [opensky] username and password")
        return cls(user, password, str(path))

    @classmethod
    def discover(cls) -> Credentials:
        creds = cls.from_env()
        if creds is not None:
            return creds
        candidates = conf_candidates()
        if os.environ.get(CONF_ENV) and not candidates[0].is_file():
            raise OpenSkyAuthError(f"${CONF_ENV} points to a missing file: {candidates[0]}")
        for path in candidates:
            if path.is_file():
                return cls.from_conf(path)
        tried = ", ".join(str(p) for p in candidates)
        raise OpenSkyAuthError(
            f"No OpenSky credentials: set OPENSKY_USERNAME/OPENSKY_PASSWORD or create "
            f"{CONF_NAME} (tried {tried}); see README 'ADS-B data'."
        )


class TokenProvider:
    """Caches the OpenSky JWT and refreshes it ``margin_s`` before expiry."""

    def __init__(self, creds: Credentials, margin_s: float = 60.0) -> None:
        self._creds = creds
        self._margin_s = margin_s
        self._token: str | None = None
        self._expires_at = 0.0

    def token(self, force_refresh: bool = False) -> str:
        if force_refresh or self._token is None or time.time() >= self._expires_at - self._margin_s:
            self._refresh()
        assert self._token is not None
        return self._token

    def _refresh(self) -> None:
        resp = requests.post(
            TOKEN_URL,
            data={
                "client_id": "trino-client",
                "grant_type": "password",
                "username": self._creds.username,
                "password": self._creds.password,
            },
            timeout=30,
        )
        if resp.status_code in (400, 401):
            try:  # Keycloak's reason, e.g. "invalid_grant: Invalid user credentials"
                body = resp.json()
                reason = f": {body.get('error')}: {body.get('error_description')}"
            except ValueError:
                reason = ""
            raise OpenSkyAuthError(
                f"OpenSky rejected the credentials for {self._creds.username!r} "
                f"from {self._creds.source} (HTTP {resp.status_code}{reason})"
            )
        resp.raise_for_status()
        body = resp.json()
        self._token = body["access_token"]
        self._expires_at = time.time() + float(body.get("expires_in", 300))
        log.debug("refreshed OpenSky token (expires in %ss)", body.get("expires_in"))


class OpenSkyTrino:
    """Runs queries against OpenSky's Trino with token refresh and retry."""

    def __init__(
        self,
        tokens: TokenProvider,
        username: str,
        max_attempts: int = 4,
        backoff_s: float = 15.0,
        request_timeout_s: float = 900.0,
    ) -> None:
        self._tokens = tokens
        self._username = username
        self._max_attempts = max_attempts
        self._backoff_s = backoff_s
        self._timeout = request_timeout_s

    @classmethod
    def discover(cls, **kwargs: Any) -> OpenSkyTrino:
        creds = Credentials.discover()
        log.info("OpenSky user %s (credentials from %s)", creds.username, creds.source)
        return cls(TokenProvider(creds), creds.username, **kwargs)

    def run(self, sql: str) -> tuple[list[str], Sequence[Sequence[Any]]]:
        from trino.exceptions import TrinoUserError

        force_refresh = False
        for attempt in range(1, self._max_attempts + 1):
            try:
                return self._run_once(sql, self._tokens.token(force_refresh))
            except (TrinoUserError, OpenSkyAuthError):
                raise  # bad SQL or bad credentials: retrying will not help
            except Exception as exc:  # network, server, or expired-token errors
                if attempt == self._max_attempts:
                    raise
                force_refresh = "401" in str(exc) or "nauthorized" in str(exc)
                wait = self._backoff_s * 2 ** (attempt - 1)
                log.warning(
                    "query failed (attempt %d/%d): %s; retrying in %.0fs",
                    attempt, self._max_attempts, str(exc).splitlines()[0][:200], wait,
                )
                time.sleep(wait)
        raise AssertionError("unreachable")

    def _run_once(self, sql: str, token: str) -> tuple[list[str], Sequence[Sequence[Any]]]:
        import trino
        from trino.auth import JWTAuthentication

        conn = trino.dbapi.connect(
            host=TRINO_HOST,
            port=443,
            http_scheme="https",
            user=self._username,
            auth=JWTAuthentication(token),
            catalog=TRINO_CATALOG,
            schema=TRINO_SCHEMA,
            request_timeout=self._timeout,
        )
        try:
            cur = conn.cursor()
            cur.execute(sql)
            rows = cur.fetchall()
            columns = [d[0] for d in cur.description]
            return columns, rows
        finally:
            conn.close()
