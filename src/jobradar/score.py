"""Rank the skills the profile lacks across many jobs. Pure.

score(skill) = demand × pay factor, over jobs the owner can apply to (remote, target role,
eligible), so eligibility is already in the weighting:
- demand: jobs requiring the skill count 1, jobs listing it as nice to have count 0.5;
- pay factor: median annual USD salary of the jobs that ask for the skill divided by the
  median of all jobs with a salary, clamped to [0.5, 2], and 1 when fewer than 3 of those
  jobs state a USD salary. Only USD salaries are used until exchange rates are added.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from statistics import median

from jobradar.extract.schema import JobRecord, Salary
from jobradar.profile import Level, Profile

MIN_SALARIES = 3
PAY_FACTOR_BOUNDS = (0.5, 2.0)
_ANNUAL = {"year": 1, "month": 12, "hour": 2080}


def annual_usd(salary: Salary | None) -> float | None:
    """Midpoint of a USD range, per year; None for other currencies or no salary."""
    if salary is None or salary.currency != "USD" or salary.min is None:
        return None
    high = salary.max if salary.max is not None else salary.min
    return (salary.min + high) / 2 * _ANNUAL.get(salary.period or "year", 1)


@dataclass(frozen=True)
class SkillDemand:
    skill_id: str
    level: Level  # the profile's level for it
    required_in: int
    nice_in: int
    median_usd: float | None
    pay_factor: float
    score: float


def rank_skills(records: Sequence[JobRecord], profile: Profile) -> list[SkillDemand]:
    """Every skill asked for, with its score; highest score first."""
    pay = [p for r in records if (p := annual_usd(r.salary)) is not None]
    overall = median(pay) if len(pay) >= MIN_SALARIES else None
    skills = {req.skill_id for r in records for req in r.requirements}
    ranked = []
    for skill_id in skills:
        required_in = sum(skill_id in r.required_skills for r in records)
        nice_in = sum(
            skill_id in r.nice_skills and skill_id not in r.required_skills for r in records
        )
        salaries = [
            p
            for r in records
            if skill_id in r.required_skills | r.nice_skills
            and (p := annual_usd(r.salary)) is not None
        ]
        median_usd = median(salaries) if salaries else None
        pay_factor = 1.0
        if overall and median_usd is not None and len(salaries) >= MIN_SALARIES:
            low, high = PAY_FACTOR_BOUNDS
            pay_factor = min(high, max(low, median_usd / overall))
        demand = required_in + 0.5 * nice_in
        ranked.append(
            SkillDemand(
                skill_id=skill_id,
                level=profile.level(skill_id),
                required_in=required_in,
                nice_in=nice_in,
                median_usd=median_usd,
                pay_factor=pay_factor,
                score=demand * pay_factor,
            )
        )
    return sorted(ranked, key=lambda d: (-d.score, d.skill_id))


def missing_skills(ranked: Sequence[SkillDemand]) -> list[SkillDemand]:
    """The gaps: skills the profile does not list as strong, highest score first."""
    return [d for d in ranked if d.level is not Level.STRONG]
