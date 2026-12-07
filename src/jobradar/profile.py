"""The owner's skills profile (config/profile.yaml, git-ignored; see profile.example.yaml)."""

from __future__ import annotations

import logging
from enum import StrEnum
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator

log = logging.getLogger(__name__)

CEFR = ("A1", "A2", "B1", "B2", "C1", "C2")


class Level(StrEnum):
    STRONG = "strong"
    PARTIAL = "partial"
    NONE = "none"


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class SkillEvidence(_Strict):
    id: str = Field(min_length=1)
    level: Level
    evidence: tuple[str, ...] = ()

    @field_validator("evidence")
    @classmethod
    def _links_only(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        for link in value:
            if not link.startswith(("https://", "http://")):
                raise ValueError(f"evidence must be a public link, got {link!r}")
        return value


class EligibilityPrefs(_Strict):
    base_country: str = "BR"
    accept: tuple[str, ...] = ("anywhere", "latam", "americas", "brazil")


class Profile(_Strict):
    skills: tuple[SkillEvidence, ...] = ()
    eligibility: EligibilityPrefs = EligibilityPrefs()
    english: str = "B2"

    @field_validator("english")
    @classmethod
    def _cefr(cls, value: str) -> str:
        if value.upper() not in CEFR:
            raise ValueError(f"english must be a CEFR level {CEFR}, got {value!r}")
        return value.upper()

    @field_validator("skills")
    @classmethod
    def _unique(cls, value: tuple[SkillEvidence, ...]) -> tuple[SkillEvidence, ...]:
        ids = [s.id for s in value]
        duplicates = sorted({i for i in ids if ids.count(i) > 1})
        if duplicates:
            raise ValueError(f"skills listed twice: {duplicates}")
        return value

    def level(self, skill_id: str) -> Level:
        for skill in self.skills:
            if skill.id == skill_id:
                return skill.level
        return Level.NONE

    def evidence(self, skill_id: str) -> tuple[str, ...]:
        return next((s.evidence for s in self.skills if s.id == skill_id), ())


def load_profile(config_dir: Path) -> tuple[Profile, Path]:
    """The real profile if present, else the committed example (with a warning)."""
    path = config_dir / "profile.yaml"
    if not path.exists():
        path = config_dir / "profile.example.yaml"
        log.warning("config/profile.yaml not found; using the example profile")
    with path.open(encoding="utf-8") as handle:
        return Profile.model_validate(yaml.safe_load(handle) or {}), path
