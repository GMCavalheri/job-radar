"""Rule-based extraction on short synthetic ads written to look like real ones."""

from __future__ import annotations

from pathlib import Path

import pytest

from jobradar.extract.rules import (
    boilerplate_lines,
    extract,
    extract_degree,
    extract_english,
    extract_seniority,
    extract_skills,
    extract_timezones,
    extract_years,
    parse_salary,
)
from jobradar.extract.schema import Salary
from jobradar.extract.taxonomy import load_taxonomy
from jobradar.normalize import html_to_text

TAXONOMY = load_taxonomy(Path(__file__).parents[2] / "config" / "taxonomy.yaml")

AD = html_to_text(
    """<p>We build predictive maintenance software for manufacturing plants.</p>
    <h3>What you will do</h3><ul><li>Build data pipelines in Python and Spark on AWS</li></ul>
    <h3>Requirements</h3><ul>
    <li>5+ years of experience in data engineering; 2+ years with Airflow</li>
    <li>Experience with Weibull analysis or survival analysis</li>
    <li>Bachelor's or Master's degree in Engineering</li>
    <li>Advanced English (C1)</li>
    <li>Kubernetes experience is a plus</li>
    <li>No prior Tableau experience required</li></ul>
    <p>Nice to have: dbt, Snowflake</p>
    <h3>Industry</h3><ul><li>Background in the energy sector</li></ul>
    <h3>Benefits</h3><ul><li>Learning budget for Power BI courses</li></ul>
    <p>Compensation: $90,000 - $120,000 USD per year.</p>
    <p>Overlap with US time zones (EST), UTC-3 to UTC-5.</p>"""
)


def test_sections_decide_required_and_nice() -> None:
    record = extract("Senior Data Engineer", AD, "", TAXONOMY)
    assert record.required_skills == {
        "python",
        "spark",
        "aws",
        "etl",
        "airflow",
        "weibull",
        "survival_analysis",
        "predictive_maintenance",  # named in the intro: the product is the job's subject
        "energy",  # domain named in a section
    }
    assert record.nice_skills == {"kubernetes", "dbt", "snowflake"}


def test_intro_domains_negations_and_benefits_are_not_requirements() -> None:
    skills = {r.skill_id for r in extract_skills(AD, TAXONOMY)}
    assert "manufacturing" not in skills  # company intro, not a requirement
    assert "tableau" not in skills  # "No prior Tableau experience required"
    assert "power_bi" not in skills  # benefits section


def test_evidence_is_the_line_that_mentions_the_skill() -> None:
    weibull = next(r for r in extract_skills(AD, TAXONOMY) if r.skill_id == "weibull")
    assert weibull.evidence == "- Experience with Weibull analysis or survival analysis"


def test_a_skill_both_required_and_nice_counts_as_required() -> None:
    text = "Requirements:\n- Python\nNice to have:\n- Python 3.12 typing"
    assert [(r.skill_id, r.required) for r in extract_skills(text, TAXONOMY)] == [("python", True)]


def test_a_content_line_that_starts_like_a_heading_keeps_its_skills() -> None:
    text = "Requirements\n- Python\nExperience with Spark\nSkills\nSQL"
    assert {r.skill_id for r in extract_skills(text, TAXONOMY)} == {"python", "spark", "sql"}


@pytest.mark.parametrize(
    ("line", "skills"),
    [
        ("Proficiency in Python or R.", {"python", "r"}),
        ("R&D team in São Paulo", set()),
        ("Strong in Go and/or Rust", {"go", "rust"}),
        ("Go to market with our sales team", set()),
        ("Advanced Excel and SQL", {"excel", "sql"}),
        ("You excel at communication", set()),
        ("data mining and NLP", {"nlp"}),
        ("APM tools like Datadog", set()),
        ("Experience with C++ and C#", {"cpp"}),
        ("PySpark, Delta Lake and MLflow", {"spark", "databricks", "mlops"}),
    ],
)
def test_taxonomy_whole_words_and_case_sensitive_names(line: str, skills: set[str]) -> None:
    assert set(TAXONOMY.match(line)) == skills


@pytest.mark.parametrize(
    ("text", "years"),
    [
        ("Requirements:\n- 5+ years of experience; 2+ years with Spark", 5),
        ("- 3-5 years of professional experience", 3),
        ("- At least 7 yrs experience in data", 7),
        ("- Mínimo de 4 anos de experiência com Python", 4),
        ("- We have been around for 10 years", None),  # no experience word
        ("Nice to have:\n- 8+ years of experience", None),  # not a requirement
        ("- 50 years of experience combined in our team? no: 50 is out of range", None),
    ],
)
def test_years_of_experience(text: str, years: int | None) -> None:
    assert extract_years(text) == years


@pytest.mark.parametrize(
    ("text", "degree"),
    [
        ("- Bachelor's or Master's degree in Computer Science", "bachelor"),
        ("- MSc or PhD in Statistics", "master"),
        ("- PhD in Mechanical Engineering", "phd"),
        ("- BS/MS in a quantitative field", "bachelor"),
        ("- Degree in Engineering or equivalent experience", "bachelor"),
        ("Preferred:\n- Master's degree", None),
        ("- 3 years of experience", None),
    ],
)
def test_degree(text: str, degree: str | None) -> None:
    assert extract_degree(text) == degree


@pytest.mark.parametrize(
    ("text", "level"),
    [
        ("- Advanced English (C1)", "C1"),
        ("- English level B2 or higher", "B2"),
        ("- Fluent English, written and spoken", "C1"),
        ("- Native-level English", "C2"),
        ("- Upper-intermediate English", "B2"),
        ("- Inglês avançado", "C1"),
        ("- Conversational English is enough", "B1"),
        ("- You will work in English", None),  # no level stated
        ("- 5 years of Python", None),
    ],
)
def test_english_level(text: str, level: str | None) -> None:
    assert extract_english(text) == level


@pytest.mark.parametrize(
    ("text", "salary"),
    [
        (
            "$90,000 - $120,000 USD per year",
            Salary(min=90000, max=120000, currency="USD", period="year"),
        ),
        ("$120k-$150k", Salary(min=120000, max=150000, currency="USD", period="year")),
        ("USD 5,000 - 9,500 per month", Salary(min=5000, max=9500, currency="USD", period="month")),
        ("€60.000 - €75.000", Salary(min=60000, max=75000, currency="EUR", period="year")),
        (
            "R$ 15.000 a R$ 18.000 por mês",
            Salary(min=15000, max=18000, currency="BRL", period="month"),
        ),
        ("$50-$75 /hour", Salary(min=50, max=75, currency="USD", period="hour")),
        ("$80k - 100k CAD", Salary(min=80000, max=100000, currency="CAD", period="year")),
        (
            "USD 70,000 - 112,000 per-year-salary",
            Salary(min=70000, max=112000, currency="USD", period="year"),
        ),
        ("We raised $20M in Series A", None),
        ("$5 coffee budget", None),
        ("no salary here", None),
    ],
)
def test_salary(text: str, salary: Salary | None) -> None:
    assert parse_salary(text) == salary


def test_salary_prefers_the_sources_structured_field() -> None:
    record = extract("Data Engineer", "Pay: $10k-$20k per month", "USD 100,000 - 120,000", TAXONOMY)
    assert record.salary == Salary(min=100000, max=120000, currency="USD", period="year")


def test_timezones() -> None:
    assert extract_timezones(AD) == ("UTC-3", "UTC-5", "EST", "US time zones")
    assert extract_timezones("- 4 hours overlap with Eastern business hours") == (
        "Eastern time zones",
    )
    assert extract_timezones("- PT is our language") == ()  # no time-zone context


@pytest.mark.parametrize(
    ("title", "level"),
    [
        ("Senior Data Engineer", "senior"),
        ("Sr. ML Engineer", "senior"),
        ("Staff Reliability Engineer", "staff"),
        ("Senior Staff Data Scientist", "staff"),
        ("Engineering Manager, Data", "manager"),
        ("Data Engineer II", "mid"),
        ("Engenheiro de Dados Pleno", "mid"),
        ("Junior Data Analyst", "junior"),
        ("Data Science Intern", "intern"),
        ("Data Engineer", None),
    ],
)
def test_seniority(title: str, level: str | None) -> None:
    assert extract_seniority(title) == level


BOILER = (
    "Acme is the pioneer of connected operations for manufacturing, energy and aviation "
    "customers around the world."
)


def test_paragraphs_repeated_across_a_companys_ads_are_boilerplate() -> None:
    texts = [
        f"{BOILER}\nRequirements:\n- Python and SQL, 5 years of experience\n- Ad {i}"
        for i in range(3)
    ]
    found = boilerplate_lines(texts)
    assert found == frozenset({BOILER})  # repeated bullets are never boilerplate
    assert boilerplate_lines(texts[:2]) == frozenset()  # needs three ads

    plain = extract("Data Engineer", "Requirements:\n" + BOILER, "", TAXONOMY)
    cleaned = extract("Data Engineer", "Requirements:\n" + BOILER, "", TAXONOMY, found)
    assert {"manufacturing", "aviation"} <= plain.required_skills
    assert cleaned.required_skills == set()
