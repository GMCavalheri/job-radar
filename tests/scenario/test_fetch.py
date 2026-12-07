"""The whole fetch stage against a real store, with HTTP served from recorded fixtures."""

from __future__ import annotations

import sqlite3
from datetime import timedelta
from pathlib import Path

import httpx
import pytest

from jobradar import cli
from jobradar.config import SourcesConfig, load_sources_config
from jobradar.http import PoliteClient, SqliteHttpCache
from jobradar.pipeline import fetch_all
from jobradar.sources import build_tasks
from tests.conftest import T0, Opener

ROOT = Path(__file__).parents[2]
FIXTURES = ROOT / "tests" / "fixtures"
CONFIG = load_sources_config(ROOT / "config" / "sources.yaml")
BROKEN_BOARD = "/v1/boards/konux/jobs"


class FixtureServer:
    """Routes each source's URL to its fixture; empty pages end pagination."""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        host, path, params = request.url.host, request.url.path, request.url.params
        if path == BROKEN_BOARD:
            return httpx.Response(500)
        if host == "remotive.com":
            return self._file("remotive.json")
        if host == "remoteok.com":
            return self._file("remoteok.json")
        if host == "himalayas.app":
            first = params.get("page") == "1" and params.get("q") == "data engineer"
            return self._file("himalayas_search.json") if first else httpx.Response(200, json={})
        if host == "weworkremotely.com":
            if request.headers.get("If-None-Match") == '"wwr-v1"':
                return httpx.Response(304)
            return self._file("weworkremotely.rss", headers={"ETag": '"wwr-v1"'})
        if host == "www.arbeitnow.com":
            return self._file("arbeitnow.json")
        if host == "boards-api.greenhouse.io":
            return self._file("greenhouse.json") if "/augury/" in path else self._empty("jobs")
        if host == "api.lever.co":
            return self._file("lever.json") if path.endswith("/arcadia") else self._empty(None)
        if host == "api.ashbyhq.com":
            return self._file("ashby.json") if path.endswith("/aquant") else self._empty("jobs")
        return httpx.Response(404)

    @staticmethod
    def _file(name: str, headers: dict[str, str] | None = None) -> httpx.Response:
        return httpx.Response(200, content=(FIXTURES / name).read_bytes(), headers=headers)

    @staticmethod
    def _empty(key: str | None) -> httpx.Response:
        return httpx.Response(200, json=[] if key is None else {key: []})


def make_test_client(server: FixtureServer, conn: sqlite3.Connection) -> PoliteClient:
    return PoliteClient(
        transport=httpx.MockTransport(server),
        cache=SqliteHttpCache(conn),
        max_retries=1,
        sleep=lambda _s: None,
    )


def test_a_full_fetch_stores_every_source_and_isolates_the_broken_board(open_db: Opener) -> None:
    conn = open_db()
    server = FixtureServer()
    tasks = build_tasks(CONFIG)
    with make_test_client(server, conn) as client:
        results = fetch_all(conn, tasks, client, now=T0)

    failed = [r for r in results if not r.ok]
    assert [r.source for r in failed] == ["greenhouse/konux"]
    assert "500" in (failed[0].error or "")
    assert len(results) == len(tasks)

    per_source = dict(conn.execute("SELECT source, count(*) FROM jobs GROUP BY source").fetchall())
    assert per_source == {
        "remotive": 3,
        "remoteok": 2,
        "himalayas": 2,
        "weworkremotely": 2,
        "arbeitnow": 2,  # the on-site job is dropped (remote_only)
        "greenhouse": 2,
        "lever": 2,
        "ashby": 2,
    }
    statuses = dict(conn.execute("SELECT status, count(*) FROM runs GROUP BY status").fetchall())
    assert statuses == {"ok": len(tasks) - 1, "failed": 1}


def test_a_second_weekly_fetch_adds_nothing_and_uses_conditional_get(open_db: Opener) -> None:
    conn = open_db()
    server = FixtureServer()
    tasks = [t for t in build_tasks(CONFIG) if t.label in {"remotive", "weworkremotely"}]
    with make_test_client(server, conn) as client:
        first = fetch_all(conn, tasks, client, now=T0)
        second = fetch_all(conn, tasks, client, now=T0 + timedelta(days=7))
    assert [r.stats.inserted for r in first if r.stats] == [3, 2]
    assert [(r.stats.inserted, r.stats.unchanged) for r in second if r.stats] == [(0, 3), (0, 2)]
    wwr = [r for r in server.requests if r.url.host == "weworkremotely.com"]
    conditional = [r.headers.get("If-None-Match") for r in wwr]
    assert conditional == [None] * 4 + ['"wwr-v1"'] * 4  # 4 feeds, twice


def test_cli_fetch_reports_per_source_and_fails_when_a_source_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("JOBRADAR_DB", str(tmp_path / "store.sqlite3"))
    monkeypatch.setenv("JOBRADAR_CONFIG_DIR", str(ROOT / "config"))
    server = FixtureServer()
    monkeypatch.setattr(cli, "make_client", lambda _cfg, conn: make_test_client(server, conn))

    assert cli.main(["fetch", "--only", "remotive", "greenhouse/augury"]) == 0
    out = capsys.readouterr().out
    assert "2/2 sources ok" in out

    assert cli.main(["fetch", "--only", "greenhouse/konux"]) == 1
    assert "FAILED" in capsys.readouterr().out

    assert cli.main(["fetch", "--only", "nothing-matches"]) == 2


def test_make_client_builds_a_polite_client_from_config(open_db: Opener) -> None:
    client = cli.make_client(SourcesConfig(), open_db())
    client.close()


def test_when_the_network_is_down_the_run_stops_after_a_short_streak(open_db: Opener) -> None:
    conn = open_db()
    attempts: list[str] = []

    def no_dns(request: httpx.Request) -> httpx.Response:
        attempts.append(request.url.host)
        raise httpx.ConnectError("[Errno -2] Name or service not known", request=request)

    tasks = build_tasks(CONFIG)
    client = PoliteClient(
        transport=httpx.MockTransport(no_dns), max_retries=1, sleep=lambda _s: None
    )
    with client:
        results = fetch_all(conn, tasks, client, now=T0)
    assert len(results) == len(tasks)
    assert all(r.unreachable and not r.ok for r in results)
    assert len(attempts) == 3 * 2  # three sources tried, two attempts each, then stop
    skipped = [r for r in results if r.error == "skipped: network unreachable"]
    assert len(skipped) == len(tasks) - 3


def test_one_unreachable_host_does_not_stop_the_others(open_db: Opener) -> None:
    conn = open_db()
    server = FixtureServer()

    def flaky(request: httpx.Request) -> httpx.Response:
        if request.url.host == "remoteok.com":
            raise httpx.ConnectTimeout("timed out", request=request)
        return server(request)

    tasks = [t for t in build_tasks(CONFIG) if t.label in {"remotive", "remoteok", "arbeitnow"}]
    client = PoliteClient(
        transport=httpx.MockTransport(flaky), max_retries=1, sleep=lambda _s: None
    )
    with client:
        results = fetch_all(conn, tasks, client, now=T0)
    assert [(r.source, r.ok) for r in results] == [
        ("remotive", True),
        ("remoteok", False),
        ("arbeitnow", True),
    ]
