"""Pydantic models shared by every stage of the pipeline."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator


class RawJob(BaseModel):
    """One job ad exactly as a source returned it, before any filtering or extraction.

    ``location`` keeps the source's own wording ("Remote (US only)", "LATAM", "Worldwide"),
    because the eligibility parser needs the original phrasing.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    source: str = Field(min_length=1)
    source_id: str = Field(min_length=1)
    url: str = Field(min_length=1)
    title: str = Field(min_length=1)
    company: str = Field(min_length=1)
    location: str = ""
    description_html: str = ""
    tags: tuple[str, ...] = ()
    salary_raw: str = ""
    posted_at: datetime | None = None
    fetched_at: datetime

    @field_validator("fetched_at", "posted_at")
    @classmethod
    def _require_timezone(cls, value: datetime | None) -> datetime | None:
        if value is not None and value.tzinfo is None:
            raise ValueError("timestamps must be timezone-aware")
        return value
