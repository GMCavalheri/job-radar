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


class Requirement(BaseModel):
    """One skill an ad asks for, with the line that mentions it."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    skill_id: str
    required: bool
    evidence: str = Field(max_length=300)


class Salary(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    min: float | None = None
    max: float | None = None
    currency: str | None = None  # ISO 4217 code
    period: str | None = None  # year, month, hour


class JobRecord(BaseModel):
    """What an extractor read from one version of one ad (the evaluation compares these)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    requirements: tuple[Requirement, ...] = ()
    years_min: int | None = Field(default=None, ge=0, le=30)
    degree: str | None = None  # bachelor, master, phd
    english: str | None = None  # CEFR level asked for
    salary: Salary | None = None
    timezones: tuple[str, ...] = ()
    seniority: str | None = None  # intern, junior, mid, senior, staff, principal, lead, manager

    @property
    def required_skills(self) -> set[str]:
        return {r.skill_id for r in self.requirements if r.required}

    @property
    def nice_skills(self) -> set[str]:
        return {r.skill_id for r in self.requirements if not r.required}
