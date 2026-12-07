"""SQLite store: schema migrations, idempotent job ingestion and the run log.

Concurrency model: every write runs inside ``BEGIN IMMEDIATE``, which takes SQLite's write
lock before the first read, so a read-then-write sequence cannot interleave with another
process doing the same (a weekly timer and a manual run, for example). Readers are never
blocked thanks to WAL mode.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from jobradar.extract.schema import RawJob
from jobradar.normalize import content_hash, dedupe_key, html_to_text

BUSY_TIMEOUT_MS = 30_000

# Migrations are append-only and expand-only (add tables and columns, never rename or drop),
# so a previous release still runs against a newer database: see docs/RUNBOOK.md.
MIGRATIONS: tuple[str, ...] = (
    """
    CREATE TABLE jobs (
        id                  INTEGER PRIMARY KEY,
        source              TEXT NOT NULL,
        source_id           TEXT NOT NULL,
        url                 TEXT NOT NULL,
        title               TEXT NOT NULL,
        company             TEXT NOT NULL,
        location            TEXT NOT NULL,
        tags                TEXT NOT NULL,
        salary_raw          TEXT NOT NULL,
        posted_at           TEXT,
        description_html    TEXT NOT NULL,
        description_text    TEXT NOT NULL,
        content_hash        TEXT NOT NULL,
        dedupe_key          TEXT NOT NULL,
        duplicate_of        INTEGER REFERENCES jobs(id),
        version             INTEGER NOT NULL DEFAULT 1,
        content_fetched_at  TEXT NOT NULL,
        first_seen          TEXT NOT NULL,
        last_seen           TEXT NOT NULL,
        UNIQUE (source, source_id)
    );
    CREATE INDEX jobs_dedupe_key ON jobs(dedupe_key);
    CREATE TABLE runs (
        id          INTEGER PRIMARY KEY,
        source      TEXT NOT NULL,
        started_at  TEXT NOT NULL,
        finished_at TEXT,
        status      TEXT NOT NULL CHECK (status IN ('running', 'ok', 'failed')),
        fetched     INTEGER NOT NULL DEFAULT 0,
        inserted    INTEGER NOT NULL DEFAULT 0,
        updated     INTEGER NOT NULL DEFAULT 0,
        unchanged   INTEGER NOT NULL DEFAULT 0,
        stale       INTEGER NOT NULL DEFAULT 0,
        error       TEXT
    );
    """,
    """
    CREATE TABLE http_cache (
        url           TEXT PRIMARY KEY,
        etag          TEXT,
        last_modified TEXT,
        body          TEXT NOT NULL,
        stored_at     TEXT NOT NULL
    );
    """,
)


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _iso(value: datetime | None) -> str | None:
    return None if value is None else value.astimezone(UTC).isoformat()


def connect(path: Path | str) -> sqlite3.Connection:
    """Open the store, creating the file and applying pending migrations."""
    if str(path) != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    # isolation_level=None: no implicit transactions; `transaction()` manages them.
    conn = sqlite3.connect(path, timeout=BUSY_TIMEOUT_MS / 1000, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    migrate(conn)
    return conn


@contextmanager
def transaction(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """Write transaction that holds the database write lock from its first statement."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    conn.execute("COMMIT")


def migrate(conn: sqlite3.Connection) -> int:
    """Apply pending migrations; returns the schema version reached."""
    with transaction(conn):
        current = int(conn.execute("PRAGMA user_version").fetchone()[0])
        for number, script in enumerate(MIGRATIONS[current:], start=current + 1):
            for statement in filter(str.strip, script.split(";")):
                conn.execute(statement)
            conn.execute(f"PRAGMA user_version = {number}")
    return len(MIGRATIONS)


@dataclass(frozen=True)
class IngestStats:
    fetched: int = 0
    inserted: int = 0
    updated: int = 0
    unchanged: int = 0
    stale: int = 0


def _ingest_one(conn: sqlite3.Connection, job: RawJob) -> str:
    """Insert or update one job; returns which counter it falls under."""
    text = html_to_text(job.description_html)
    chash = content_hash(job.title, job.company, text, job.location, job.salary_raw)
    fetched_at = _iso(job.fetched_at)
    row = conn.execute(
        "SELECT id, content_hash, content_fetched_at FROM jobs WHERE source = ? AND source_id = ?",
        (job.source, job.source_id),
    ).fetchone()
    if row is None:
        dkey = dedupe_key(job.title, job.company)
        # Same role at the same company on another source, or the same ad text reposted on
        # this source (one posting per city, say). Same-source ads with the same title but
        # different text are different openings and are kept apart.
        original = conn.execute(
            "SELECT id FROM jobs WHERE dedupe_key = ? AND duplicate_of IS NULL "
            "AND (source != ? OR description_text = ?) ORDER BY id LIMIT 1",
            (dkey, job.source, text),
        ).fetchone()
        conn.execute(
            """INSERT INTO jobs (source, source_id, url, title, company, location, tags,
                   salary_raw, posted_at, description_html, description_text, content_hash,
                   dedupe_key, duplicate_of, content_fetched_at, first_seen, last_seen)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                job.source,
                job.source_id,
                job.url,
                job.title,
                job.company,
                job.location,
                "\n".join(job.tags),
                job.salary_raw,
                _iso(job.posted_at),
                job.description_html,
                text,
                chash,
                dkey,
                None if original is None else original["id"],
                fetched_at,
                fetched_at,
                fetched_at,
            ),
        )
        return "inserted"
    conn.execute(
        "UPDATE jobs SET last_seen = max(last_seen, ?) WHERE id = ?", (fetched_at, row["id"])
    )
    if row["content_hash"] == chash:
        return "unchanged"
    if fetched_at is None or fetched_at <= row["content_fetched_at"]:
        # A snapshot older than the stored content (a slow concurrent run) never overwrites it.
        return "stale"
    conn.execute(
        """UPDATE jobs SET url = ?, title = ?, company = ?, location = ?, tags = ?,
               salary_raw = ?, posted_at = ?, description_html = ?, description_text = ?,
               content_hash = ?, content_fetched_at = ?, version = version + 1
           WHERE id = ?""",
        (
            job.url,
            job.title,
            job.company,
            job.location,
            "\n".join(job.tags),
            job.salary_raw,
            _iso(job.posted_at),
            job.description_html,
            text,
            chash,
            fetched_at,
            row["id"],
        ),
    )
    return "updated"


def ingest(conn: sqlite3.Connection, jobs: Iterable[RawJob]) -> IngestStats:
    """Store a batch atomically: either every job in it is applied or none is.

    Idempotent: ingesting the same batch again changes nothing but ``last_seen``.
    """
    counts = {"inserted": 0, "updated": 0, "unchanged": 0, "stale": 0}
    fetched = 0
    with transaction(conn):
        for job in jobs:
            fetched += 1
            counts[_ingest_one(conn, job)] += 1
    return IngestStats(fetched=fetched, **counts)


def start_run(conn: sqlite3.Connection, source: str) -> int:
    with transaction(conn):
        cursor = conn.execute(
            "INSERT INTO runs (source, started_at, status) VALUES (?, ?, 'running')",
            (source, _now()),
        )
    assert cursor.lastrowid is not None
    return cursor.lastrowid


def abandon_stale_runs(conn: sqlite3.Connection, started_before: datetime) -> int:
    """Mark runs still `running` that started before the cutoff as failed: their process was
    killed (SIGKILL, power loss) before it could record the outcome. Returns how many."""
    with transaction(conn):
        cursor = conn.execute(
            """UPDATE runs SET status = 'failed', finished_at = ?,
                   error = 'abandoned: the process ended before the run finished'
               WHERE status = 'running' AND started_at < ?""",
            (_now(), started_before.astimezone(UTC).isoformat()),
        )
    return cursor.rowcount


def finish_run(
    conn: sqlite3.Connection, run_id: int, stats: IngestStats | None, error: str | None = None
) -> None:
    stats = stats or IngestStats()
    with transaction(conn):
        conn.execute(
            """UPDATE runs SET finished_at = ?, status = ?, fetched = ?, inserted = ?,
                   updated = ?, unchanged = ?, stale = ?, error = ?
               WHERE id = ?""",
            (
                _now(),
                "failed" if error else "ok",
                stats.fetched,
                stats.inserted,
                stats.updated,
                stats.unchanged,
                stats.stale,
                error,
                run_id,
            ),
        )


def canonical_jobs(
    conn: sqlite3.Connection, seen_since: datetime | None = None
) -> list[sqlite3.Row]:
    """Jobs that are not a duplicate of another, optionally only those seen since a date."""
    since = "" if seen_since is None else seen_since.astimezone(UTC).isoformat()
    return conn.execute(
        """SELECT id, source, source_id, url, title, company, location, salary_raw, posted_at,
                  description_text, version, first_seen, last_seen
           FROM jobs WHERE duplicate_of IS NULL AND last_seen >= ? ORDER BY id""",
        (since,),
    ).fetchall()
