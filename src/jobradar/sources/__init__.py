"""Source registry: turns config/sources.yaml into a list of fetch tasks."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from functools import partial

from jobradar.config import SourcesConfig
from jobradar.extract.schema import RawJob
from jobradar.http import PoliteClient
from jobradar.sources import arbeitnow, ats, himalayas, remoteok, remotive, weworkremotely

Fetch = Callable[[PoliteClient, datetime], list[RawJob]]


@dataclass(frozen=True)
class SourceTask:
    """One logged run: a source, or one company on an ATS (`greenhouse/augury`)."""

    label: str
    fetch: Fetch


def build_tasks(cfg: SourcesConfig) -> list[SourceTask]:
    s = cfg.sources
    tasks: list[SourceTask] = []

    def add(enabled: bool, label: str, fn: Callable[..., list[RawJob]], **kwargs: object) -> None:
        if enabled:
            tasks.append(
                SourceTask(label, lambda client, now: fn(client, fetched_at=now, **kwargs))
            )

    add(s.remotive.enabled, "remotive", remotive.fetch)
    add(s.remoteok.enabled, "remoteok", remoteok.fetch)
    add(
        s.himalayas.enabled and bool(s.himalayas.queries),
        "himalayas",
        himalayas.fetch,
        queries=s.himalayas.queries,
        country=s.himalayas.country,
        max_pages=s.himalayas.max_pages,
    )
    add(
        s.weworkremotely.enabled and bool(s.weworkremotely.feeds),
        "weworkremotely",
        weworkremotely.fetch,
        feeds=s.weworkremotely.feeds,
    )
    add(
        s.arbeitnow.enabled,
        "arbeitnow",
        arbeitnow.fetch,
        max_pages=s.arbeitnow.max_pages,
        remote_only=s.arbeitnow.remote_only,
    )
    boards = (
        ("greenhouse", cfg.watchlist.greenhouse, ats.fetch_greenhouse),
        ("lever", cfg.watchlist.lever, ats.fetch_lever),
        ("ashby", cfg.watchlist.ashby, ats.fetch_ashby),
    )
    for name, tokens, fn in boards:
        for token in tokens:
            tasks.append(SourceTask(f"{name}/{token}", partial(_board, fn, token)))
    return tasks


def _board(
    fn: Callable[[PoliteClient, str, datetime], list[RawJob]],
    token: str,
    client: PoliteClient,
    now: datetime,
) -> list[RawJob]:
    return fn(client, token, now)
