"""Filters on real phrasings: the location strings come from stored ads (2026-12-06) and the
plan's list of tricky cases."""

from __future__ import annotations

import pytest

from jobradar.filters import (
    Eligibility,
    Status,
    accepts,
    classify_eligibility,
    is_remote,
    is_target_role,
    residency_restrictions,
)

E, R, U = Status.ELIGIBLE, Status.RESTRICTED, Status.UNKNOWN


@pytest.mark.parametrize(
    ("location", "status", "scope"),
    [
        # open to Brazil
        ("Worldwide", E, "anywhere"),
        ("Anywhere in the World", E, "anywhere"),
        ("Latin America", E, "latam"),
        ("LATAM, Europe, USA, Canada, APAC", E, "latam"),
        ("Americas, LATAM, Canada, USA timezones", E, "latam"),
        ("Remote — LATAM time zones", E, "latam"),
        ("Remote (Brazil)", E, "brazil"),
        ("Brasil", E, "brazil"),
        ("Albania; Argentina; Brazil; Canada; United States", E, "brazil"),
        ("Americas", E, "americas"),
        ("South America", E, "latam"),
        # restricted
        ("US Only", R, "us"),
        ("Remote (US only)", R, "us"),
        ("USA", R, "us"),
        ("U.S.", R, "us"),
        ("USA, Canada, USA timezones", R, "us"),
        ("Canada Only", R, "canada"),
        ("UK Only", R, "uk"),
        ("Europe", R, "europe"),
        ("Europe, EMEA, Germany, European timezones", R, "europe"),
        ("Remote EU", R, "eu"),
        ("North America", R, "north_america"),
        ("Asia", R, "apac"),
        ("Oceania", R, "apac"),
        ("Germany (remote)", R, "countries"),
        ("Toronto", R, "countries"),
        ("Worldwide (US preferred, Canada)", R, "us"),  # a named region narrows "worldwide"
        # no information
        ("", U, "unknown"),
        ("Remote", U, "unknown"),
    ],
)
def test_eligibility_from_the_location_field(location: str, status: Status, scope: str) -> None:
    result = classify_eligibility(location)
    assert (result.status, result.scope) == (status, scope)


@pytest.mark.parametrize(
    ("description", "expected"),
    [
        ("You must be authorised to work in the EU.", ["eu"]),
        ("Candidates must reside in the United States.", ["us"]),
        ("You must be legally authorized to work in the U.S. without sponsorship", ["us"]),
        ("must be based in the UK and able to travel", ["uk"]),
        ("This role requires US citizenship and an active security clearance.", ["us"]),
        ("Applicants must be located in Germany or Austria.", ["countries"]),
        ("You must be based in Latin America (UTC-3 to UTC-6).", []),
        ("must be authorized to work in any country we hire in", []),
        ("Work with us from anywhere! We value autonomy.", []),
        ("Our customers are in the US and Europe.", []),
    ],
)
def test_residency_phrases_in_the_description(description: str, expected: list[str]) -> None:
    assert residency_restrictions(description) == expected


def test_a_description_restriction_overrides_a_worldwide_badge() -> None:
    result = classify_eligibility("Worldwide", "Note: you must reside in the United States.")
    assert result == Eligibility(R, "us", "description: us")


def test_brazil_in_the_location_wins_over_a_generic_description_phrase() -> None:
    result = classify_eligibility("Brazil, Argentina", "must be located in the Americas")
    assert (result.status, result.scope) == (E, "brazil")


@pytest.mark.parametrize(
    ("source", "location", "remote"),
    [
        ("remotive", "USA", True),
        ("weworkremotely", "", True),
        ("arbeitnow", "Berlin (remote)", True),
        ("arbeitnow", "Berlin", False),
        ("lever", "Remote; remote; US", True),
        ("lever", "New York; onsite; US", False),
        ("lever", "Boston; hybrid", False),
        ("ashby", "Tel Aviv, IL; Remote; Hybrid; Israel", False),  # workplaceType wins
        ("ashby", "Remote - LATAM", True),
        ("greenhouse", "San Francisco, CA", False),
        ("greenhouse", "Remote, Americas", True),
    ],
)
def test_remote(source: str, location: str, remote: bool) -> None:
    assert is_remote(source, location) is remote


INCLUDE = ("reliability", "data engineer", "data scientist", "machine learning", "ml engineer")
EXCLUDE = ("site reliability", "sales", "intern")


@pytest.mark.parametrize(
    ("title", "target"),
    [
        ("Senior Reliability Engineer", True),
        ("Data Engineer II", True),
        ("Sr. Data Scientist \u2013 Predictive Maintenance", True),
        ("ML Engineer (LLM)", True),
        ("Machine Learning Researcher", True),
        ("Site Reliability Engineer", False),
        ("Data Engineering Intern", False),
        ("Sales Data Analyst", False),
        ("Big Data Engineers wanted", False),  # whole words only: "engineers" is not listed
        ("Frontend Engineer", False),
    ],
)
def test_target_role(title: str, target: bool) -> None:
    assert is_target_role(title, INCLUDE, EXCLUDE) is target


def test_accepts_follows_the_profile_scopes() -> None:
    accept = ["anywhere", "latam", "americas", "brazil"]
    assert accepts(classify_eligibility("Worldwide"), accept)
    assert not accepts(classify_eligibility("US Only"), accept)
    assert not accepts(classify_eligibility("Remote"), accept)
    assert not accepts(classify_eligibility("Americas"), ["brazil"])
