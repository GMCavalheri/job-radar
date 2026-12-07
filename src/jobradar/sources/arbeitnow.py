"""Arbeitnow free job-board API (mostly Germany and Europe)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from jobradar.extract.schema import RawJob
from jobradar.http import PoliteClient
from jobradar.sources.base import from_epoch

NAME = "arbeitnow"
URL = "https://www.arbeitnow.com/api/job-board-api"


def parse(payload: dict[str, Any], fetched_at: datetime, remote_only: bool) -> list[RawJob]:
    return [
        RawJob(
            source=NAME,
            source_id=job["slug"],
            url=job["url"],
            title=job["title"],
            company=job["company_name"],
            location=f"{job.get('location') or ''} (remote)"
            if job.get("remote")
            else job.get("location") or "",
            description_html=job.get("description") or "",
            tags=tuple([*job.get("tags", ()), *job.get("job_types", ())]),
            posted_at=from_epoch(job.get("created_at")),
            fetched_at=fetched_at,
        )
        for job in payload.get("data", [])
        if job.get("remote") or not remote_only
    ]


def fetch(
    client: PoliteClient, max_pages: int, remote_only: bool, fetched_at: datetime
) -> list[RawJob]:
    jobs: list[RawJob] = []
    for page in range(1, max_pages + 1):
        payload = client.get_json(URL, {"page": page})
        jobs.extend(parse(payload, fetched_at, remote_only))
        if not (payload.get("links") or {}).get("next"):
            break
    return jobs
