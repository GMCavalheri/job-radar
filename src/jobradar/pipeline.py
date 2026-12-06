"""Orchestration: run each source's batch inside a logged run, isolating failures."""

from __future__ import annotations

import logging
import sqlite3
from collections.abc import Callable, Iterable
from dataclasses import dataclass

from jobradar.extract.schema import RawJob
from jobradar.store import IngestStats, finish_run, ingest, start_run

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class RunResult:
    source: str
    run_id: int
    stats: IngestStats | None
    error: str | None

    @property
    def ok(self) -> bool:
        return self.error is None


def run_source(
    conn: sqlite3.Connection, source: str, fetch: Callable[[], Iterable[RawJob]]
) -> RunResult:
    """Fetch and store one source. A failure is recorded in the run log, never raised,
    so one broken source cannot stop the others; nothing from a failed batch is stored."""
    run_id = start_run(conn, source)
    log.info("run started", extra={"run_id": run_id, "source": source})
    try:
        stats = ingest(conn, fetch())
    except Exception as exc:
        error = f"{type(exc).__name__}: {exc}"
        finish_run(conn, run_id, None, error)
        log.error("run failed", extra={"run_id": run_id, "source": source, "error": error})
        return RunResult(source, run_id, None, error)
    finish_run(conn, run_id, stats)
    log.info(
        "run finished",
        extra={"run_id": run_id, "source": source, **stats.__dict__},
    )
    return RunResult(source, run_id, stats, None)
