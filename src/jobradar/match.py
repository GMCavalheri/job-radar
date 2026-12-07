"""Profile vs requirements: one gap card per job. Pure."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from jobradar.extract.schema import JobRecord
from jobradar.profile import CEFR, Level, Profile

REQUIRED_WEIGHT = 1.0
NICE_WEIGHT = 0.5
# Ranking shrinks the match toward 0 by this many weight units, so an ad that names one or
# two skills cannot outrank one that names ten: 2 of 2 ranks at 0.5, 8 of 10 at 0.67.
RANK_PRIOR = 2.0
_CREDIT = {Level.STRONG: 1.0, Level.PARTIAL: 0.5, Level.NONE: 0.0}


class Fit(StrEnum):
    HAVE = "have"
    PARTIAL = "partial"
    MISSING = "missing"


_FIT = {Level.STRONG: Fit.HAVE, Level.PARTIAL: Fit.PARTIAL, Level.NONE: Fit.MISSING}


@dataclass(frozen=True)
class SkillGap:
    skill_id: str
    required: bool
    fit: Fit
    evidence: tuple[str, ...]  # the profile's links for this skill


@dataclass(frozen=True)
class GapCard:
    skills: tuple[SkillGap, ...]
    match: float  # 0..1, required skills weigh 1, nice-to-have 0.5
    english_ok: bool | None  # None when the ad states no level
    earned: float = 0.0  # weight the profile covers (strong 1, partial 0.5)
    total: float = 0.0  # weight of every skill the ad asks for

    @property
    def rank_score(self) -> float:
        """The match, discounted when the ad names few skills: earned / (total + prior)."""
        return self.earned / (self.total + RANK_PRIOR)

    def by_fit(self, fit: Fit) -> list[SkillGap]:
        return [s for s in self.skills if s.fit is fit]


def english_ok(asked: str | None, have: str) -> bool | None:
    if asked is None or asked not in CEFR:
        return None
    return CEFR.index(have) >= CEFR.index(asked)


def gap_card(record: JobRecord, profile: Profile) -> GapCard:
    skills = tuple(
        SkillGap(
            skill_id=req.skill_id,
            required=req.required,
            fit=_FIT[profile.level(req.skill_id)],
            evidence=profile.evidence(req.skill_id),
        )
        for req in record.requirements
    )
    total = sum(REQUIRED_WEIGHT if s.required else NICE_WEIGHT for s in skills)
    earned = sum(
        (REQUIRED_WEIGHT if s.required else NICE_WEIGHT) * _CREDIT[profile.level(s.skill_id)]
        for s in skills
    )
    return GapCard(
        skills=tuple(sorted(skills, key=lambda s: (not s.required, s.fit, s.skill_id))),
        match=earned / total if total else 0.0,
        english_ok=english_ok(record.english, profile.english),
        earned=earned,
        total=total,
    )
