"""Remote OK public API. Terms: followed link back to Remote OK, name it, no logo."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from jobradar.extract.schema import RawJob
from jobradar.http import PoliteClient
from jobradar.sources.base import fix_mojibake, from_iso, salary_range

NAME = "remoteok"
URL = "https://remoteok.com/api"


def parse(payload: list[dict[str, Any]], fetched_at: datetime) -> list[RawJob]:
    jobs = []
    for job in payload:
        if "id" not in job:  # the first element is the legal notice
            continue
        jobs.append(
            RawJob(
                source=NAME,
                source_id=str(job["id"]),
                url=job["url"],
                title=fix_mojibake(job["position"]),
                company=fix_mojibake(job["company"]),
                location=fix_mojibake(job.get("location") or ""),
                description_html=fix_mojibake(job.get("description") or ""),
                tags=tuple(job.get("tags") or ()),
                salary_raw=salary_range(job.get("salary_min"), job.get("salary_max"), "USD"),
                posted_at=from_iso(job.get("date")),
                fetched_at=fetched_at,
            )
        )
    return jobs


def fetch(client: PoliteClient, fetched_at: datetime) -> list[RawJob]:
    return parse(client.get_json(URL), fetched_at)
