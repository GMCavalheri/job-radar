"""Himalayas public jobs API (search endpoint). Terms clause 30A allows API use."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from jobradar.extract.schema import RawJob
from jobradar.http import PoliteClient
from jobradar.sources.base import from_epoch, salary_range

NAME = "himalayas"
SEARCH_URL = "https://himalayas.app/jobs/api/search"


def _location(job: dict[str, Any]) -> str:
    countries = job.get("locationRestrictions") or []
    return "Worldwide" if not countries else "; ".join(countries)


def parse(payload: dict[str, Any], fetched_at: datetime) -> list[RawJob]:
    return [
        RawJob(
            source=NAME,
            source_id=job["guid"],
            url=job["guid"],
            title=job["title"],
            company=job["companyName"],
            location=_location(job),
            description_html=job.get("description") or job.get("excerpt") or "",
            tags=tuple(job.get("categories") or ()),
            salary_raw=salary_range(
                job.get("minSalary"),
                job.get("maxSalary"),
                job.get("currency"),
                job.get("salaryPeriod"),
            ),
            posted_at=from_epoch(job.get("pubDate")),
            fetched_at=fetched_at,
        )
        for job in payload.get("jobs", [])
    ]


def fetch(
    client: PoliteClient,
    queries: tuple[str, ...],
    country: str,
    max_pages: int,
    fetched_at: datetime,
) -> list[RawJob]:
    jobs: dict[str, RawJob] = {}
    for query in queries:
        for page in range(1, max_pages + 1):
            params: dict[str, str | int] = {
                "q": query,
                "country": country,
                "page": page,
                "sort": "recent",
                "ai_training": "hide",  # leave out annotation / model-evaluation gig work
            }
            batch = parse(client.get_json(SEARCH_URL, params), fetched_at)
            if not batch:  # pages can be short before the end; only an empty one ends it
                break
            for job in batch:
                jobs.setdefault(job.source_id, job)
    return list(jobs.values())
