"""Shared test helpers."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from jobradar.extract.schema import RawJob
from jobradar.store import connect

T0 = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)

Opener = Callable[[], sqlite3.Connection]


def make_job(**overrides: Any) -> RawJob:
    fields: dict[str, Any] = {
        "source": "test",
        "source_id": "1",
        "url": "https://example.com/jobs/1",
        "title": "Reliability Data Scientist",
        "company": "Example Analytics Inc.",
        "location": "Remote (Worldwide)",
        "description_html": "<p>We need <b>Python</b> and Weibull analysis.</p>",
        "fetched_at": T0,
    }
    fields.update(overrides)
    return RawJob(**fields)


@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    return tmp_path / "jobradar.sqlite3"


@pytest.fixture
def open_db(db_path: Path) -> Iterator[Opener]:
    """Opens connections to the test store and closes them all at teardown."""
    opened: list[sqlite3.Connection] = []

    def _open() -> sqlite3.Connection:
        opened.append(connect(db_path))
        return opened[-1]

    yield _open
    for conn in opened:
        conn.close()
