"""Polite HTTP: per-host spacing, retries with backoff, conditional GET.

Every network call in Job Radar goes through `PoliteClient`, so the limits recorded in
docs/sources.md are enforced in one place.
"""

from __future__ import annotations

import email.utils
import json
import logging
import sqlite3
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Protocol
from urllib.parse import urlsplit

import httpx

from jobradar import __version__

log = logging.getLogger(__name__)

USER_AGENT = f"job-radar/{__version__}"
RETRYABLE_STATUS = frozenset({429, 500, 502, 503, 504})
MAX_RETRY_AFTER_SECONDS = 300.0


class FetchError(RuntimeError):
    """A request failed for good: a non-retryable status or retries exhausted."""


class NetworkError(FetchError):
    """Retries exhausted without ever getting an HTTP response (DNS, refused, timeout)."""


@dataclass(frozen=True)
class CachedResponse:
    etag: str | None
    last_modified: str | None
    body: str


class HttpCache(Protocol):
    def get(self, url: str) -> CachedResponse | None: ...
    def put(self, url: str, entry: CachedResponse) -> None: ...


class SqliteHttpCache:
    """Conditional-GET validators and bodies, kept in the store's `http_cache` table."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def get(self, url: str) -> CachedResponse | None:
        row = self._conn.execute(
            "SELECT etag, last_modified, body FROM http_cache WHERE url = ?", (url,)
        ).fetchone()
        return None if row is None else CachedResponse(row[0], row[1], row[2])

    def put(self, url: str, entry: CachedResponse) -> None:
        self._conn.execute(
            """INSERT INTO http_cache (url, etag, last_modified, body, stored_at)
               VALUES (?, ?, ?, ?, ?)
               ON CONFLICT (url) DO UPDATE SET etag = excluded.etag,
                   last_modified = excluded.last_modified, body = excluded.body,
                   stored_at = excluded.stored_at""",
            (url, entry.etag, entry.last_modified, entry.body, datetime.now(UTC).isoformat()),
        )


def _retry_after_seconds(value: str | None) -> float | None:
    """Parse a Retry-After header: delta-seconds or an HTTP date."""
    if not value:
        return None
    try:
        return max(0.0, float(value))
    except ValueError:
        pass
    try:
        when = email.utils.parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=UTC)
    return max(0.0, (when - datetime.now(UTC)).total_seconds())


class PoliteClient:
    def __init__(
        self,
        *,
        min_interval: float = 2.0,
        timeout: float = 30.0,
        max_retries: int = 3,
        backoff_base: float = 2.0,
        cache: HttpCache | None = None,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._client = httpx.Client(
            headers={"User-Agent": USER_AGENT, "Accept-Encoding": "gzip"},
            timeout=timeout,
            follow_redirects=True,
            transport=transport,
        )
        self._min_interval = min_interval
        self._max_retries = max_retries
        self._backoff_base = backoff_base
        self._cache = cache
        self._sleep = sleep
        self._clock = clock
        self._last_request: dict[str, float] = {}

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> PoliteClient:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    def _wait_for_host(self, url: str) -> None:
        host = urlsplit(url).netloc
        last = self._last_request.get(host)
        if last is not None:
            remaining = self._min_interval - (self._clock() - last)
            if remaining > 0:
                self._sleep(remaining)
        self._last_request[host] = self._clock()

    def _request(
        self, url: str, params: Mapping[str, str | int] | None, headers: Mapping[str, str]
    ) -> httpx.Response:
        attempt = 0
        while True:
            self._wait_for_host(url)
            try:
                response = self._client.get(url, params=params, headers=headers)
            except httpx.TransportError as exc:
                response_missing = True
                reason: str = f"{type(exc).__name__}: {exc}"
                delay = self._backoff_base * 2**attempt
            else:
                if response.status_code not in RETRYABLE_STATUS:
                    if response.status_code >= 400 and response.status_code != 304:
                        raise FetchError(f"GET {response.request.url} -> {response.status_code}")
                    return response
                response_missing = False
                reason = f"HTTP {response.status_code}"
                retry_after = _retry_after_seconds(response.headers.get("Retry-After"))
                delay = (
                    min(retry_after, MAX_RETRY_AFTER_SECONDS)
                    if retry_after is not None
                    else self._backoff_base * 2**attempt
                )
            if attempt >= self._max_retries:
                error = NetworkError if response_missing else FetchError
                raise error(f"GET {url} failed after {attempt + 1} attempts: {reason}")
            log.warning("retrying", extra={"url": url, "reason": reason, "delay": delay})
            self._sleep(delay)
            attempt += 1

    def get_text(self, url: str, params: Mapping[str, str | int] | None = None) -> str:
        """GET a body as text. With a cache, sends If-None-Match / If-Modified-Since and
        returns the cached body on 304 Not Modified."""
        cached = self._cache.get(str(httpx.URL(url, params=params))) if self._cache else None
        headers: dict[str, str] = {}
        if cached is not None:
            if cached.etag:
                headers["If-None-Match"] = cached.etag
            if cached.last_modified:
                headers["If-Modified-Since"] = cached.last_modified
        response = self._request(url, params, headers)
        key = str(response.request.url)
        if response.status_code == 304:
            if cached is None:
                raise FetchError(f"GET {key} -> 304 without a cached body")
            log.info("not modified", extra={"url": key})
            return cached.body
        if self._cache is not None and (
            response.headers.get("ETag") or response.headers.get("Last-Modified")
        ):
            self._cache.put(
                key,
                CachedResponse(
                    response.headers.get("ETag"),
                    response.headers.get("Last-Modified"),
                    response.text,
                ),
            )
        return response.text

    def get_json(self, url: str, params: Mapping[str, str | int] | None = None) -> Any:
        text = self.get_text(url, params)
        try:
            return json.loads(text)
        except json.JSONDecodeError as exc:
            raise FetchError(f"GET {url}: response is not JSON ({exc})") from exc
