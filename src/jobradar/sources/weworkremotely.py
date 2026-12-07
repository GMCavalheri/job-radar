"""We Work Remotely category RSS feeds, fetched with conditional GET."""

from __future__ import annotations

import calendar
import re
from datetime import UTC, datetime
from typing import Any

import feedparser

from jobradar.extract.schema import RawJob
from jobradar.http import PoliteClient
from jobradar.sources.base import join_nonempty

NAME = "weworkremotely"
FEED_URL = "https://weworkremotely.com/categories/{feed}.rss"
_FLAG = re.compile("[\U0001f1e6-\U0001f1ff]+\\s*")


def _published(entry: Any) -> datetime | None:
    parsed = entry.get("published_parsed")
    return None if parsed is None else datetime.fromtimestamp(calendar.timegm(parsed), UTC)


def parse(rss: str, fetched_at: datetime) -> list[RawJob]:
    jobs = []
    for entry in feedparser.parse(rss).entries:
        company, _, title = entry.get("title", "").partition(": ")
        if not title:  # no "Company: " prefix
            company, title = "", company
        jobs.append(
            RawJob(
                source=NAME,
                source_id=entry["id"],
                url=entry["id"],
                title=title.strip(),
                company=company.strip() or "unknown",
                location=join_nonempty(
                    [entry.get("region"), _FLAG.sub("", entry.get("country") or "")]
                ),
                description_html=entry.get("summary", ""),
                tags=tuple(s.strip() for s in (entry.get("skills") or "").split(",") if s.strip()),
                posted_at=_published(entry),
                fetched_at=fetched_at,
            )
        )
    return jobs


def fetch(client: PoliteClient, feeds: tuple[str, ...], fetched_at: datetime) -> list[RawJob]:
    jobs: dict[str, RawJob] = {}
    for feed in feeds:
        for job in parse(client.get_text(FEED_URL.format(feed=feed)), fetched_at):
            jobs.setdefault(job.source_id, job)
    return list(jobs.values())
