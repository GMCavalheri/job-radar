"""Public job-board APIs of Greenhouse, Lever and Ashby, for the company watch-list.

These ATS boards list every opening, on-site ones included; the filters stage keeps the
remote ones. `source_id` is prefixed with the board token, which is unique per company.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from jobradar.extract.schema import RawJob
from jobradar.http import PoliteClient
from jobradar.sources.base import (
    from_epoch,
    from_iso,
    join_nonempty,
    salary_range,
    unescape_html,
)

GREENHOUSE_URL = "https://boards-api.greenhouse.io/v1/boards/{token}/jobs"
LEVER_URL = "https://api.lever.co/v0/postings/{token}"
ASHBY_URL = "https://api.ashbyhq.com/posting-api/job-board/{token}"


def parse_greenhouse(payload: dict[str, Any], token: str, fetched_at: datetime) -> list[RawJob]:
    return [
        RawJob(
            source="greenhouse",
            source_id=f"{token}:{job['id']}",
            url=job["absolute_url"],
            title=job["title"],
            company=job.get("company_name") or token,
            location=join_nonempty(
                [(job.get("location") or {}).get("name")]
                + [o.get("name") for o in job.get("offices") or ()]
            ),
            description_html=unescape_html(job.get("content") or ""),
            tags=tuple(d["name"] for d in job.get("departments") or () if d.get("name")),
            posted_at=from_iso(job.get("first_published") or job.get("updated_at")),
            fetched_at=fetched_at,
        )
        for job in payload.get("jobs", [])
    ]


def _lever_html(job: dict[str, Any]) -> str:
    parts = [job.get("opening") or "", job.get("description") or ""]
    for block in job.get("lists") or ():
        parts.append(f"<h3>{block.get('text', '')}</h3><ul>{block.get('content', '')}</ul>")
    parts.append(job.get("additional") or "")
    return "\n".join(p for p in parts if p)


def parse_lever(payload: list[dict[str, Any]], token: str, fetched_at: datetime) -> list[RawJob]:
    jobs = []
    for job in payload:
        categories = job.get("categories") or {}
        salary = job.get("salaryRange") or {}
        jobs.append(
            RawJob(
                source="lever",
                source_id=f"{token}:{job['id']}",
                url=job["hostedUrl"],
                title=job["text"],
                company=token,
                location=join_nonempty(
                    [
                        *(categories.get("allLocations") or [categories.get("location")]),
                        job.get("workplaceType"),
                        job.get("country"),
                    ]
                ),
                description_html=_lever_html(job),
                tags=tuple(
                    t
                    for t in (categories.get(k) for k in ("department", "team", "commitment"))
                    if t
                ),
                salary_raw=salary_range(
                    salary.get("min"),
                    salary.get("max"),
                    salary.get("currency"),
                    salary.get("interval"),
                ),
                posted_at=from_epoch(job.get("createdAt")),
                fetched_at=fetched_at,
            )
        )
    return jobs


def parse_ashby(payload: dict[str, Any], token: str, fetched_at: datetime) -> list[RawJob]:
    jobs = []
    for job in payload.get("jobs", []):
        if not job.get("isListed", True):
            continue
        address = ((job.get("address") or {}).get("postalAddress") or {}).get("addressCountry")
        compensation = job.get("compensation") or {}
        jobs.append(
            RawJob(
                source="ashby",
                source_id=f"{token}:{job['id']}",
                url=job["jobUrl"],
                title=job["title"],
                company=token,
                location=join_nonempty(
                    [
                        job.get("location"),
                        *(s.get("location") for s in job.get("secondaryLocations") or ()),
                        "Remote" if job.get("isRemote") else None,
                        job.get("workplaceType"),
                        address,
                    ]
                ),
                description_html=job.get("descriptionHtml") or "",
                tags=tuple(t for t in (job.get("department"), job.get("team")) if t),
                salary_raw=compensation.get("scrapeableCompensationSalarySummary")
                or compensation.get("compensationTierSummary")
                or "",
                posted_at=from_iso(job.get("publishedAt")),
                fetched_at=fetched_at,
            )
        )
    return jobs


def fetch_greenhouse(client: PoliteClient, token: str, fetched_at: datetime) -> list[RawJob]:
    url = GREENHOUSE_URL.format(token=token)
    return parse_greenhouse(client.get_json(url, {"content": "true"}), token, fetched_at)


def fetch_lever(client: PoliteClient, token: str, fetched_at: datetime) -> list[RawJob]:
    url = LEVER_URL.format(token=token)
    return parse_lever(client.get_json(url, {"mode": "json"}), token, fetched_at)


def fetch_ashby(client: PoliteClient, token: str, fetched_at: datetime) -> list[RawJob]:
    url = ASHBY_URL.format(token=token)
    return parse_ashby(client.get_json(url, {"includeCompensation": "true"}), token, fetched_at)
