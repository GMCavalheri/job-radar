from __future__ import annotations

from datetime import date

import pytest

from jobradar.extract.schema import JobRecord, Requirement, Salary
from jobradar.filters import Eligibility, Status
from jobradar.match import Fit, english_ok, gap_card
from jobradar.profile import Level, Profile
from jobradar.report import ReportData, ReportJob, SourceHealth, render
from jobradar.score import annual_usd, missing_skills, rank_skills
from tests.unit.test_rules import TAXONOMY

LINK = "https://github.com/example/weibull"
PROFILE = Profile.model_validate(
    {
        "skills": [
            {"id": "python", "level": "strong", "evidence": [LINK]},
            {"id": "weibull", "level": "strong", "evidence": [LINK]},
            {"id": "spark", "level": "partial"},
        ],
        "english": "B2",
    }
)
# strong in five skills, so tests can build ads that name many skills the profile has
BROAD = Profile.model_validate(
    {
        "skills": [
            {"id": i, "level": "strong"} for i in ("python", "weibull", "sql", "etl", "docker")
        ]
    }
)


def record(required: list[str], nice: list[str] = (), salary: Salary | None = None,
           english: str | None = None) -> JobRecord:  # fmt: skip
    reqs = [Requirement(skill_id=s, required=True, evidence=s) for s in required]
    reqs += [Requirement(skill_id=s, required=False, evidence=s) for s in nice]
    return JobRecord(requirements=tuple(reqs), salary=salary, english=english)


def usd(k: int) -> Salary:
    return Salary(min=k * 1000, max=k * 1000, currency="USD", period="year")


def test_gap_card_weighs_required_skills_double_and_partial_half() -> None:
    card = gap_card(record(["python", "spark", "airflow"], ["dbt"]), PROFILE)
    # earned: python 1 + spark 0.5 + airflow 0 + dbt 0 = 1.5 of 3.5
    assert card.match == pytest.approx(1.5 / 3.5)
    assert [s.skill_id for s in card.by_fit(Fit.HAVE)] == ["python"]
    assert [s.skill_id for s in card.by_fit(Fit.PARTIAL)] == ["spark"]
    assert [(s.skill_id, s.required) for s in card.by_fit(Fit.MISSING)] == [
        ("airflow", True),
        ("dbt", False),
    ]
    assert card.by_fit(Fit.HAVE)[0].evidence == (LINK,)


def test_an_ad_with_no_skills_matches_zero() -> None:
    card = gap_card(record([]), PROFILE)
    assert card.match == card.rank_score == 0.0


def test_rank_score_discounts_ads_that_name_few_skills() -> None:
    one = gap_card(record(["python"]), PROFILE)
    two = gap_card(record(["python", "weibull"]), PROFILE)
    many = gap_card(record(["python", "weibull", "spark", "airflow"], ["dbt"]), PROFILE)
    assert one.match == two.match == 1.0
    assert many.match == pytest.approx(2.5 / 4.5)
    assert one.rank_score == pytest.approx(1 / 3)
    assert two.rank_score == pytest.approx(2 / 4)
    assert many.rank_score == pytest.approx(2.5 / 6.5)
    five_of_five = gap_card(record(["python", "weibull", "sql", "etl", "docker"]), BROAD)
    assert five_of_five.rank_score == pytest.approx(5 / 7)
    assert five_of_five.rank_score > two.rank_score > one.rank_score


@pytest.mark.parametrize(
    ("asked", "have", "ok"),
    [("C1", "B2", False), ("B2", "B2", True), ("B1", "C1", True), (None, "B2", None)],
)
def test_english(asked: str | None, have: str, ok: bool | None) -> None:
    assert english_ok(asked, have) is ok


def test_a_skill_listed_as_strong_never_appears_as_missing() -> None:
    records = [record(["python", "weibull", "airflow"], ["spark"]) for _ in range(5)]
    ranked = rank_skills(records, PROFILE)
    missing = {d.skill_id for d in missing_skills(ranked)}
    assert missing == {"airflow", "spark"}  # partial is still a gap
    for r in records:
        assert all(
            s.fit is not Fit.MISSING for s in gap_card(r, PROFILE).skills if s.skill_id == "python"
        )


def test_demand_counts_required_once_and_nice_half() -> None:
    records = [record(["airflow"]), record(["airflow"]), record([], ["airflow"]), record(["dbt"])]
    ranked = {d.skill_id: d for d in rank_skills(records, PROFILE)}
    assert (ranked["airflow"].required_in, ranked["airflow"].nice_in) == (2, 1)
    assert ranked["airflow"].score == 2.5
    assert ranked["dbt"].score == 1.0


def test_better_paid_skills_rank_higher_at_equal_demand() -> None:
    records = [record(["airflow"], salary=usd(200)) for _ in range(3)]
    records += [record(["dbt"], salary=usd(100)) for _ in range(3)]
    ranked = rank_skills(records, PROFILE)
    assert [d.skill_id for d in ranked] == ["airflow", "dbt"]
    assert ranked[0].pay_factor == pytest.approx(200 / 150)
    assert ranked[1].pay_factor == pytest.approx(100 / 150)


def test_pay_factor_needs_three_salaries_and_is_clamped() -> None:
    few = [record(["airflow"], salary=usd(900)), record(["dbt"], salary=usd(10))]
    assert {d.pay_factor for d in rank_skills(few, PROFILE)} == {1.0}
    many = [record(["airflow"], salary=usd(1000)) for _ in range(3)]
    many += [record(["dbt"], salary=usd(10)) for _ in range(30)]
    ranked = {d.skill_id: d for d in rank_skills(many, PROFILE)}
    assert ranked["airflow"].pay_factor == 2.0
    assert ranked["dbt"].pay_factor == 1.0  # its median equals the overall median


def test_learning_a_skill_removes_it_from_the_gaps() -> None:
    records = [record(["airflow", "dbt"]) for _ in range(3)]
    before = [d.skill_id for d in missing_skills(rank_skills(records, PROFILE))]
    learned = PROFILE.model_copy(
        update={"skills": (*PROFILE.skills, *Profile.model_validate(
            {"skills": [{"id": "airflow", "level": "strong"}]}).skills)}
    )  # fmt: skip
    after = [d.skill_id for d in missing_skills(rank_skills(records, learned))]
    assert before == ["airflow", "dbt"]
    assert after == ["dbt"]
    assert gap_card(records[0], learned).match > gap_card(records[0], PROFILE).match


@pytest.mark.parametrize(
    ("salary", "expected"),
    [
        (usd(100), 100_000),
        (Salary(min=40, max=60, currency="USD", period="hour"), 50 * 2080),
        (Salary(min=5000, max=7000, currency="USD", period="month"), 72_000),
        (Salary(min=100_000, max=None, currency="USD", period="year"), 100_000),
        (Salary(min=60_000, max=80_000, currency="EUR", period="year"), None),
        (None, None),
    ],
)
def test_annual_usd(salary: Salary | None, expected: float | None) -> None:
    assert annual_usd(salary) == expected


def test_report_renders_links_attribution_and_gaps() -> None:
    eligible = Eligibility(Status.ELIGIBLE, "latam", "LATAM")
    job = ReportJob(
        title="Reliability Data Scientist | PHM",
        company="Acme",
        source="remoteok",
        url="https://remoteok.com/remote-jobs/1",
        eligibility=eligible,
        record=record(["python", "airflow"], salary=usd(120), english="C1"),
        card=gap_card(record(["python", "airflow"], english="C1"), PROFILE),
        new=True,
    )
    data = ReportData(
        day=date(2026, 12, 7),
        profile_name="profile.yaml",
        distinct_ads=10,
        remote_ads=8,
        target_remote=[eligible, Eligibility(Status.RESTRICTED, "us", "US Only")],
        wanted=[job],
        missing=missing_skills(rank_skills([job.record], PROFILE)),
        health=[SourceHealth("remoteok", "ok", 99, None), SourceHealth("x", "failed", 0, "a|b")],
        accept=["anywhere", "latam"],
    )
    text = render(data, TAXONOMY)
    assert "# Job Radar weekly report: 2026-12-07" in text
    assert "**1 open to you** (50%" in text
    assert (
        "### [Reliability Data Scientist \\| PHM](https://remoteok.com/remote-jobs/1), Acme "
        "(via Remote OK)" in text
    )
    assert "Match 50% of 2 skills · eligibility: latam · salary: USD 120,000 per year" in text
    assert "English: C1 (below the level asked)" in text
    assert f"- Have: Python [↗]({LINK})" in text
    assert "- Missing: Apache Airflow" in text
    assert "| 1 | Apache Airflow | none | 1 | 0 | 120,000 | 1.0 |" in text
    assert "| x | failed | 0 | a\\|b |" in text
    assert PROFILE.level("airflow") is Level.NONE


def _job(title: str, required: list[str], salary: Salary | None = None) -> ReportJob:
    rec = record(required, salary=salary)
    return ReportJob(
        title=title,
        company="Acme",
        source="remotive",
        url=f"https://remotive.com/{title}",
        eligibility=Eligibility(Status.ELIGIBLE, "anywhere", "Worldwide"),
        record=rec,
        card=gap_card(rec, BROAD),
        new=False,
    )


def test_best_matching_roles_prefer_ads_naming_more_of_your_skills_then_pay() -> None:
    jobs = [
        _job("one-skill gig", ["python"], salary=usd(300)),
        _job("broad role", ["python", "weibull", "sql", "etl", "docker", "spark"]),
        _job("two skills, low pay", ["python", "weibull"], salary=usd(80)),
        _job("two skills, high pay", ["python", "weibull"], salary=usd(150)),
        _job("two skills, no pay", ["python", "weibull"]),
    ]
    data = ReportData(
        day=date(2026, 12, 7),
        profile_name="profile.yaml",
        distinct_ads=5,
        remote_ads=5,
        target_remote=[j.eligibility for j in jobs],
        wanted=jobs,
        missing=[],
        health=[],
        accept=["anywhere"],
    )
    best = render(data, TAXONOMY).split("## Best-matching")[1].split("## New")[0]
    order = [line.split("[")[1].split("]")[0] for line in best.splitlines() if line[:4] == "### "]
    assert order == [
        "broad role",
        "two skills, high pay",
        "two skills, low pay",
        "two skills, no pay",
        "one-skill gig",
    ]
