"""Orchestration: run each source's batch inside a logged run, isolating failures."""

from __future__ import annotations

import logging
import sqlite3
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import partial

from jobradar.config import TargetRoles
from jobradar.extract import rules
from jobradar.extract.schema import RawJob
from jobradar.extract.taxonomy import Taxonomy
from jobradar.filters import JobFlags, accepts, classify
from jobradar.http import NetworkError, PoliteClient
from jobradar.match import gap_card
from jobradar.profile import Profile
from jobradar.report import ReportData, ReportJob, SourceHealth
from jobradar.score import missing_skills, rank_skills
from jobradar.sources import SourceTask
from jobradar.store import (
    IngestStats,
    VersionConflict,
    abandon_stale_runs,
    canonical_jobs,
    company_texts,
    finish_run,
    ingest,
    last_runs,
    load_extractions,
    pending_extractions,
    save_extraction,
    start_run,
)

log = logging.getLogger(__name__)

# After this many sources in a row fail because no connection could be made, the network
# itself is down: the remaining sources are recorded as skipped instead of each spending
# its full retry budget (about 15 s) on a connection that cannot succeed.
UNREACHABLE_STREAK = 3
# A run still marked `running` after this long belongs to a process that was killed.
ABANDONED_AFTER = timedelta(hours=1)


@dataclass(frozen=True)
class RunResult:
    source: str
    run_id: int
    stats: IngestStats | None
    error: str | None
    unreachable: bool = False

    @property
    def ok(self) -> bool:
        return self.error is None


def run_source(
    conn: sqlite3.Connection, source: str, fetch: Callable[[], Iterable[RawJob]]
) -> RunResult:
    """Fetch and store one source. A failure is recorded in the run log, never raised,
    so one broken source cannot stop the others; nothing from a failed batch is stored.

    An interrupt (Ctrl-C, SIGTERM turned into an exception) is recorded too, then re-raised,
    so the run log never keeps a `running` row for a run that has ended.
    """
    run_id = start_run(conn, source)
    log.info("run started", extra={"run_id": run_id, "source": source})
    try:
        stats = ingest(conn, fetch())
    except Exception as exc:
        error = f"{type(exc).__name__}: {exc}"
        finish_run(conn, run_id, None, error)
        log.error("run failed", extra={"run_id": run_id, "source": source, "error": error})
        return RunResult(source, run_id, None, error, unreachable=isinstance(exc, NetworkError))
    except BaseException as exc:
        finish_run(conn, run_id, None, f"interrupted: {type(exc).__name__}")
        log.error("run interrupted", extra={"run_id": run_id, "source": source})
        raise
    finish_run(conn, run_id, stats)
    log.info(
        "run finished",
        extra={"run_id": run_id, "source": source, **stats.__dict__},
    )
    return RunResult(source, run_id, stats, None)


def _skip(conn: sqlite3.Connection, source: str, reason: str) -> RunResult:
    run_id = start_run(conn, source)
    finish_run(conn, run_id, None, reason)
    return RunResult(source, run_id, None, reason, unreachable=True)


def fetch_all(
    conn: sqlite3.Connection,
    tasks: Sequence[SourceTask],
    client: PoliteClient,
    now: datetime | None = None,
) -> list[RunResult]:
    """Run every task in turn; each is its own logged run and its own transaction."""
    fetched_at = now or datetime.now(UTC)
    abandoned = abandon_stale_runs(conn, datetime.now(UTC) - ABANDONED_AFTER)
    if abandoned:
        log.warning("marked abandoned runs as failed", extra={"count": abandoned})
    results: list[RunResult] = []
    streak = 0
    for task in tasks:
        if streak >= UNREACHABLE_STREAK:
            results.append(_skip(conn, task.label, "skipped: network unreachable"))
            continue
        result = run_source(conn, task.label, partial(task.fetch, client, fetched_at))
        streak = streak + 1 if result.unreachable else 0
        results.append(result)
    if streak >= UNREACHABLE_STREAK:
        log.error("network unreachable: remaining sources skipped")
    return results


@dataclass(frozen=True)
class ClassifiedJob:
    row: sqlite3.Row
    flags: JobFlags

    def wanted(self, accept: Sequence[str]) -> bool:
        """Remote, a target role, and open to the owner's location."""
        return self.flags.remote and self.flags.target and accepts(self.flags.eligibility, accept)


def classify_stored(
    conn: sqlite3.Connection, roles: TargetRoles, seen_since: datetime | None = None
) -> list[ClassifiedJob]:
    return [
        ClassifiedJob(
            row,
            classify(
                row["source"],
                row["title"],
                row["location"],
                row["description_text"],
                roles.include,
                roles.exclude,
            ),
        )
        for row in canonical_jobs(conn, seen_since)
    ]


@dataclass(frozen=True)
class ExtractStats:
    extracted: int
    conflicts: int


def extract_pending(conn: sqlite3.Connection, taxonomy: Taxonomy) -> ExtractStats:
    """Run the rule extractor on every distinct ad without a current extraction. An ad that
    changes meanwhile raises VersionConflict; it is skipped and picked up on the next run."""
    extracted = conflicts = 0
    version = rules.version(taxonomy)
    pending = pending_extractions(conn, rules.EXTRACTOR, version)
    boilerplate = {
        company: rules.boilerplate_lines(company_texts(conn, company))
        for company in {row["company"] for row in pending}
    }
    for row in pending:
        record = rules.extract(
            row["title"],
            row["description_text"],
            row["salary_raw"],
            taxonomy,
            boilerplate[row["company"]],
        )
        try:
            save_extraction(conn, row["id"], row["version"], rules.EXTRACTOR, record, version)
        except VersionConflict:
            conflicts += 1
            log.warning("extraction is stale, skipped", extra={"job_id": row["id"]})
            continue
        extracted += 1
    return ExtractStats(extracted, conflicts)


REPORT_WINDOW = timedelta(days=14)  # ads not seen for two weeks are treated as closed
NEW_WINDOW = timedelta(days=7)


def build_report_data(
    conn: sqlite3.Connection,
    roles: TargetRoles,
    profile: Profile,
    profile_name: str,
    now: datetime | None = None,
) -> ReportData:
    now = now or datetime.now(UTC)
    jobs = classify_stored(conn, roles, seen_since=now - REPORT_WINDOW)
    records = load_extractions(conn, rules.EXTRACTOR)
    accept = profile.eligibility.accept
    remote = [j for j in jobs if j.flags.remote]
    wanted = [
        ReportJob(
            title=j.row["title"],
            company=j.row["company"],
            source=j.row["source"],
            url=j.row["url"],
            eligibility=j.flags.eligibility,
            record=records[j.row["id"]],
            card=gap_card(records[j.row["id"]], profile),
            new=j.row["first_seen"] >= (now - NEW_WINDOW).isoformat(),
        )
        for j in remote
        if j.wanted(accept) and j.row["id"] in records
    ]
    ranked = rank_skills([w.record for w in wanted], profile)
    return ReportData(
        day=now.date(),
        profile_name=profile_name,
        distinct_ads=len(jobs),
        remote_ads=len(remote),
        target_remote=[j.flags.eligibility for j in remote if j.flags.target],
        wanted=wanted,
        missing=missing_skills(ranked),
        health=[
            SourceHealth(r["source"], r["status"], r["fetched"], r["error"])
            for r in last_runs(conn)
        ],
        accept=accept,
    )
