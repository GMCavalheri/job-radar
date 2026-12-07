"""Remotive public API. Terms: link back and name Remotive; at most ~4 requests a day."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from jobradar.extract.schema import RawJob
from jobradar.http import PoliteClient
from jobradar.sources.base import from_iso

NAME = "remotive"
URL = "https://remotive.com/api/remote-jobs"


def parse(payload: dict[str, Any], fetched_at: datetime) -> list[RawJob]:
    return [
        RawJob(
            source=NAME,
            source_id=str(job["id"]),
            url=job["url"],
            title=job["title"],
            company=job["company_name"],
            location=job.get("candidate_required_location") or "",
            description_html=job.get("description") or "",
            tags=tuple(job.get("tags") or ()),
            salary_raw=job.get("salary") or "",
            posted_at=from_iso(job.get("publication_date")),
            fetched_at=fetched_at,
        )
        for job in payload.get("jobs", [])
    ]


def fetch(client: PoliteClient, fetched_at: datetime) -> list[RawJob]:
    """One request for the whole list: Remotive asks for at most ~4 requests a day, so the
    target-role filter narrows it down locally instead of one request per category."""
    return parse(client.get_json(URL), fetched_at)
