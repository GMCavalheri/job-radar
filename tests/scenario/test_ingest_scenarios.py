"""Ingestion against a real SQLite file: idempotency, concurrency, partial failure, conflict."""

from __future__ import annotations

import threading
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from jobradar.extract.schema import RawJob
from jobradar.pipeline import run_source
from jobradar.store import (
    MIGRATIONS,
    IngestStats,
    abandon_stale_runs,
    connect,
    ingest,
    start_run,
)
from tests.conftest import T0, Opener, make_job

BATCH = [make_job(source_id=str(i), title=f"Data Engineer {i}") for i in range(25)]


def _count(open_db: Opener) -> int:
    return int(open_db().execute("SELECT count(*) FROM jobs").fetchone()[0])


def test_ingesting_the_same_batch_twice_adds_nothing(open_db: Opener) -> None:
    conn = open_db()
    week_later = [j.model_copy(update={"fetched_at": T0 + timedelta(days=7)}) for j in BATCH]
    assert ingest(conn, BATCH) == IngestStats(fetched=25, inserted=25)
    assert ingest(conn, week_later) == IngestStats(fetched=25, unchanged=25)
    assert _count(open_db) == 25
    last_seen = conn.execute("SELECT DISTINCT last_seen FROM jobs").fetchall()
    assert [r[0] for r in last_seen] == [(T0 + timedelta(days=7)).isoformat()]


def test_concurrent_runs_of_the_same_batch_store_each_job_exactly_once(
    db_path: Path, open_db: Opener
) -> None:
    connect(db_path).close()  # migrate once, as `jobradar init` would
    workers = 8
    for iteration in range(5):  # races are probabilistic: repeat the scenario
        batch = [j.model_copy(update={"source_id": f"{iteration}-{j.source_id}"}) for j in BATCH]
        barrier = threading.Barrier(workers, timeout=10)
        results: list[IngestStats] = []
        errors: list[BaseException] = []

        def worker(
            batch: list[RawJob] = batch,
            barrier: threading.Barrier = barrier,
            results: list[IngestStats] = results,
            errors: list[BaseException] = errors,
        ) -> None:
            conn = connect(db_path)  # one connection per worker, like separate processes
            try:
                barrier.wait()
                results.append(ingest(conn, batch))
            except BaseException as exc:
                errors.append(exc)
            finally:
                conn.close()

        threads = [threading.Thread(target=worker) for _ in range(workers)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=30)
        assert not errors, errors
        assert len(results) == workers
        # Exactly one run inserted each job; every other run found it already stored.
        assert sum(r.inserted for r in results) == len(batch)
        assert sum(r.unchanged for r in results) == len(batch) * (workers - 1)
        assert _count(open_db) == len(batch) * (iteration + 1)


def _crashing_after(n: int) -> Iterator[RawJob]:
    for i, job in enumerate(BATCH):
        if i == n:
            raise ConnectionError("source dropped the connection mid-page")
        yield job


def test_a_crash_midway_through_a_batch_stores_nothing_and_a_retry_stores_everything_once(
    open_db: Opener,
) -> None:
    conn = open_db()
    failed = run_source(conn, "test", lambda: _crashing_after(10))
    assert not failed.ok
    assert failed.error == "ConnectionError: source dropped the connection mid-page"
    assert _count(open_db) == 0
    run = conn.execute("SELECT status, error, fetched FROM runs WHERE id = ?", (failed.run_id,))
    assert tuple(run.fetchone()) == ("failed", failed.error, 0)

    retry = run_source(conn, "test", lambda: iter(BATCH))
    again = run_source(conn, "test", lambda: iter(BATCH))
    assert retry.stats == IngestStats(fetched=25, inserted=25)
    assert again.stats == IngestStats(fetched=25, unchanged=25)
    assert _count(open_db) == 25


def test_an_older_snapshot_never_overwrites_newer_content(open_db: Opener) -> None:
    conn = open_db()
    old = make_job(description_html="<p>Python</p>", fetched_at=T0)
    new = make_job(description_html="<p>Python and Airflow</p>", fetched_at=T0 + timedelta(hours=1))
    assert ingest(conn, [new]).inserted == 1
    # A slow run that fetched before the newer one finishes last: it must not win.
    assert ingest(conn, [old]) == IngestStats(fetched=1, stale=1)
    row = conn.execute("SELECT description_text, version FROM jobs").fetchone()
    assert tuple(row) == ("Python and Airflow", 1)


def test_a_newer_snapshot_with_changed_wording_bumps_the_version(open_db: Opener) -> None:
    conn = open_db()
    ingest(conn, [make_job(description_html="<p>Python</p>")])
    later = make_job(description_html="<p>Python, Spark</p>", fetched_at=T0 + timedelta(days=1))
    assert ingest(conn, [later]) == IngestStats(fetched=1, updated=1)
    row = conn.execute("SELECT description_text, version, first_seen FROM jobs").fetchone()
    assert tuple(row) == ("Python, Spark", 2, T0.isoformat())


def test_the_same_posting_on_two_sources_is_kept_once_and_linked(open_db: Opener) -> None:
    conn = open_db()
    ingest(conn, [make_job(source="remotive", company="Acme, Inc.")])
    ingest(conn, [make_job(source="remoteok", company="ACME", source_id="x9")])
    rows = conn.execute("SELECT id, source, duplicate_of FROM jobs ORDER BY id").fetchall()
    assert [tuple(r) for r in rows] == [(1, "remotive", None), (2, "remoteok", 1)]


def test_same_source_reposts_are_linked_but_different_openings_are_not(open_db: Opener) -> None:
    conn = open_db()
    ingest(
        conn,
        [
            make_job(source_id="a", location="Remote (Brazil)"),
            make_job(source_id="b", location="Remote (Mexico)"),
            make_job(source_id="c", description_html="<p>Another team: Spark, Airflow.</p>"),
        ],
    )
    rows = conn.execute("SELECT source_id, duplicate_of FROM jobs ORDER BY id").fetchall()
    assert [tuple(r) for r in rows] == [("a", None), ("b", 1), ("c", None)]


def test_migrations_are_idempotent_and_record_the_schema_version(
    db_path: Path, open_db: Opener
) -> None:
    connect(db_path).close()
    conn = open_db()
    assert conn.execute("PRAGMA user_version").fetchone()[0] == len(MIGRATIONS)
    assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"


def test_an_interrupted_run_is_recorded_as_failed_and_the_interrupt_propagates(
    open_db: Opener,
) -> None:
    conn = open_db()

    def interrupted() -> Iterator[RawJob]:
        yield BATCH[0]
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        run_source(conn, "test", interrupted)
    assert tuple(conn.execute("SELECT status, error FROM runs").fetchone()) == (
        "failed",
        "interrupted: KeyboardInterrupt",
    )
    assert _count(open_db) == 0


def test_runs_left_running_by_a_killed_process_are_swept_but_live_ones_are_not(
    open_db: Opener,
) -> None:
    conn = open_db()
    killed = start_run(conn, "killed")
    conn.execute(
        "UPDATE runs SET started_at = ? WHERE id = ?",
        ((datetime.now(UTC) - timedelta(hours=3)).isoformat(), killed),
    )
    live = start_run(conn, "live")  # another process, still working
    assert abandon_stale_runs(conn, datetime.now(UTC) - timedelta(hours=1)) == 1
    rows = dict(conn.execute("SELECT id, status FROM runs").fetchall())
    assert rows == {killed: "failed", live: "running"}
