"""OpenSky Network historical database access over Trino (pure Python, no Java CLI).

Credentials come from the environment, never from source:

- ``OPENSKY_USERNAME`` / ``OPENSKY_PASSWORD``: your OpenSky account (Trino access must
  be enabled on it; see https://opensky-network.org/data/trino).

A short-lived JWT is fetched from OpenSky's Keycloak with the password grant and
refreshed shortly before it expires. Transient failures are retried with backoff.
"""

from __future__ import annotations

import logging
import os
import time
from collections.abc import Sequence
from dataclasses import dataclass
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


@dataclass(frozen=True)
class Credentials:
    username: str
    password: str

    @classmethod
    def from_env(cls) -> Credentials:
        user = os.environ.get("OPENSKY_USERNAME", "").strip()
        password = os.environ.get("OPENSKY_PASSWORD", "")
        if not user or not password:
            raise OpenSkyAuthError(
                "Set OPENSKY_USERNAME and OPENSKY_PASSWORD in the environment "
                "(see README: 'ADS-B data')."
            )
        return cls(user, password)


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
            raise OpenSkyAuthError(f"OpenSky rejected the credentials (HTTP {resp.status_code})")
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
    def from_env(cls, **kwargs: Any) -> OpenSkyTrino:
        creds = Credentials.from_env()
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
