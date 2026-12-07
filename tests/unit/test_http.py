from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime

import httpx
import pytest

from jobradar.http import (
    CachedResponse,
    FetchError,
    NetworkError,
    PoliteClient,
    _retry_after_seconds,
)


class FakeTime:
    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds

    def clock(self) -> float:
        return self.now


class DictCache:
    def __init__(self) -> None:
        self.entries: dict[str, CachedResponse] = {}

    def get(self, url: str) -> CachedResponse | None:
        return self.entries.get(url)

    def put(self, url: str, entry: CachedResponse) -> None:
        self.entries[url] = entry


def client_for(
    handler: Callable[[httpx.Request], httpx.Response], **kwargs: object
) -> tuple[PoliteClient, FakeTime]:
    t = FakeTime()
    client = PoliteClient(
        transport=httpx.MockTransport(handler),
        sleep=t.sleep,
        clock=t.clock,
        **kwargs,  # type: ignore[arg-type]
    )
    return client, t


def test_user_agent_names_the_project_only() -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.headers["User-Agent"])
        return httpx.Response(200, json={})

    client, _ = client_for(handler)
    client.get_json("https://example.com/api")
    assert seen[0].startswith("job-radar/")
    assert "@" not in seen[0]


def test_retries_5xx_with_exponential_backoff_then_succeeds() -> None:
    statuses = iter([503, 502, 200])

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(next(statuses), json={"ok": True})

    client, t = client_for(handler, min_interval=0.0, backoff_base=2.0)
    assert client.get_json("https://example.com/api") == {"ok": True}
    assert t.sleeps == [2.0, 4.0]


def test_honours_retry_after_and_caps_it() -> None:
    responses = iter(
        [
            httpx.Response(429, headers={"Retry-After": "7"}),
            httpx.Response(429, headers={"Retry-After": "86400"}),
            httpx.Response(200, text="done"),
        ]
    )
    client, t = client_for(lambda _r: next(responses), min_interval=0.0)
    assert client.get_text("https://example.com/") == "done"
    assert t.sleeps == [7.0, 300.0]


def test_gives_up_after_max_retries() -> None:
    client, t = client_for(lambda _r: httpx.Response(500), min_interval=0.0, max_retries=2)
    with pytest.raises(FetchError, match="after 3 attempts: HTTP 500"):
        client.get_text("https://example.com/")
    assert len(t.sleeps) == 2


def test_network_errors_are_retried() -> None:
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            raise httpx.ConnectError("connection refused", request=request)
        return httpx.Response(200, text="ok")

    client, _ = client_for(handler, min_interval=0.0)
    assert client.get_text("https://example.com/") == "ok"
    assert calls["n"] == 2


def test_client_errors_are_not_retried() -> None:
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(404)

    client, t = client_for(handler)
    with pytest.raises(FetchError, match="404"):
        client.get_text("https://example.com/missing")
    assert calls["n"] == 1
    assert t.sleeps == []


def test_requests_to_the_same_host_are_spaced_but_other_hosts_are_not() -> None:
    client, t = client_for(lambda _r: httpx.Response(200, text="x"), min_interval=2.0)
    client.get_text("https://a.example/1")
    client.get_text("https://b.example/1")
    client.get_text("https://a.example/2")
    assert t.sleeps == [2.0]


def test_conditional_get_returns_the_cached_body_on_304() -> None:
    seen: list[str | None] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.headers.get("If-None-Match"))
        if request.headers.get("If-None-Match") == '"v1"':
            return httpx.Response(304)
        return httpx.Response(200, text="<rss/>", headers={"ETag": '"v1"'})

    cache = DictCache()
    client, _ = client_for(handler, cache=cache, min_interval=0.0)
    assert client.get_text("https://example.com/feed.rss") == "<rss/>"
    assert client.get_text("https://example.com/feed.rss") == "<rss/>"
    assert seen == [None, '"v1"']


def test_a_304_without_a_cached_body_is_an_error() -> None:
    client, _ = client_for(lambda _r: httpx.Response(304), min_interval=0.0)
    with pytest.raises(FetchError, match="304"):
        client.get_text("https://example.com/feed.rss")


def test_non_json_body_is_a_fetch_error() -> None:
    client, _ = client_for(lambda _r: httpx.Response(200, text="<html>"))
    with pytest.raises(FetchError, match="not JSON"):
        client.get_json("https://example.com/api")


def test_retry_after_parsing() -> None:
    assert _retry_after_seconds(None) is None
    assert _retry_after_seconds("garbage") is None
    assert _retry_after_seconds("-5") == 0.0
    future = format_datetime(datetime.now(UTC) + timedelta(seconds=60), usegmt=True)
    assert 50 < (_retry_after_seconds(future) or 0) <= 60


def test_exhausted_retries_without_any_response_raise_network_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no route", request=request)

    client, _ = client_for(handler, min_interval=0.0, max_retries=1)
    with pytest.raises(NetworkError):
        client.get_text("https://example.com/")
    server_error, _ = client_for(lambda _r: httpx.Response(503), min_interval=0.0, max_retries=1)
    with pytest.raises(FetchError) as info:
        server_error.get_text("https://example.com/")
    assert not isinstance(info.value, NetworkError)  # the server answered: not a network outage
