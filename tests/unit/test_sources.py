"""Every parser runs on a recorded response whose ad text was replaced by synthetic text."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from jobradar.normalize import html_to_text
from jobradar.sources import arbeitnow, ats, himalayas, remoteok, remotive, weworkremotely
from jobradar.sources.base import fix_mojibake, from_epoch, from_iso, salary_range
from tests.conftest import T0

FIXTURES = Path(__file__).parents[1] / "fixtures"


def load(name: str) -> Any:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def test_remotive() -> None:
    jobs = remotive.parse(load("remotive.json"), T0)
    assert len(jobs) == 3
    job = jobs[0]
    assert job.source == "remotive"
    assert job.url.startswith("https://remotive.com/remote-jobs/")
    assert job.location == "Worldwide"
    assert job.posted_at is not None and job.posted_at.tzinfo is not None
    assert "Weibull analysis" in html_to_text(job.description_html)


def test_remoteok_skips_the_legal_notice_and_repairs_mojibake() -> None:
    payload = load("remoteok.json")
    assert "legal" in payload[0]
    jobs = remoteok.parse(payload, T0)
    assert len(jobs) == len(payload) - 1
    text = html_to_text(jobs[0].description_html)
    assert "Team culture — remote first" in text
    assert "â" not in text
    assert jobs[0].url.startswith("https://remoteOK.com/remote-jobs/")


def test_himalayas_lists_country_restrictions_or_worldwide() -> None:
    jobs = himalayas.parse(load("himalayas_search.json"), T0)
    assert len(jobs) == 2
    assert "Brazil" in jobs[0].location.split("; ")
    assert jobs[0].url == jobs[0].source_id
    assert jobs[0].url.startswith("https://himalayas.app/companies/")
    empty = {"jobs": [{**load("himalayas_search.json")["jobs"][0], "locationRestrictions": []}]}
    assert himalayas.parse(empty, T0)[0].location == "Worldwide"


def test_weworkremotely_splits_company_from_title_and_keeps_region() -> None:
    rss = (FIXTURES / "weworkremotely.rss").read_text(encoding="utf-8")
    jobs = weworkremotely.parse(rss, T0)
    assert len(jobs) == 2
    job = jobs[0]
    assert job.company == "Sezzle"
    assert job.title.startswith("Senior Payments Engineer")
    assert job.location == "Anywhere in the World"  # <country> is the HQ, not a restriction
    assert job.posted_at == datetime(2026, 12, 5, 18, 31, 39, tzinfo=UTC)
    assert "Weibull analysis" in html_to_text(job.description_html)


def test_weworkremotely_title_without_company_prefix() -> None:
    rss = (FIXTURES / "weworkremotely.rss").read_text(encoding="utf-8")
    rss = rss.replace("<title>Sezzle: ", "<title>", 1)
    assert weworkremotely.parse(rss, T0)[0].company == "unknown"


def test_arbeitnow_keeps_only_remote_jobs_when_asked() -> None:
    payload = load("arbeitnow.json")
    assert len(arbeitnow.parse(payload, T0, remote_only=False)) == 3
    remote = arbeitnow.parse(payload, T0, remote_only=True)
    assert len(remote) == 2
    assert all(j.location.endswith("(remote)") for j in remote)


def test_greenhouse_unescapes_html_and_prefixes_ids_with_the_board() -> None:
    jobs = ats.parse_greenhouse(load("greenhouse.json"), "augury", T0)
    assert len(jobs) == 2
    assert jobs[0].source_id.startswith("augury:")
    assert jobs[0].company == "Augury"
    assert jobs[0].description_html.startswith("<p>")
    assert "Weibull analysis" in html_to_text(jobs[0].description_html)


def test_lever_builds_html_from_its_parts_and_reads_salary() -> None:
    jobs = ats.parse_lever(load("lever.json"), "arcadia", T0)
    assert len(jobs) == 2
    job = jobs[0]
    assert job.company == "arcadia"
    assert "remote" in job.location.lower()
    assert job.salary_raw == "USD 70,000 - 112,000 per-year-salary"
    text = html_to_text(job.description_html)
    assert "What you bring" in text and "- Spark" in text
    assert job.posted_at == from_epoch(1713547142802)


def test_ashby_drops_unlisted_postings() -> None:
    payload = load("ashby.json")
    jobs = ats.parse_ashby(payload, "aquant", T0)
    assert len(jobs) == 2
    assert "Remote" in jobs[0].location.split("; ")
    payload["jobs"][0]["isListed"] = False
    assert len(ats.parse_ashby(payload, "aquant", T0)) == 1


def test_base_helpers() -> None:
    assert fix_mojibake("cafÃ©") == "café"
    assert fix_mojibake("café") == "café"
    assert fix_mojibake("Ã© and ☃") == "Ã© and ☃"  # not Latin-1: untouched
    assert from_epoch(0) is None
    assert from_epoch(1_700_000_000) == from_epoch(1_700_000_000_000)
    assert from_iso("2026-12-04T16:53:08") == datetime(2026, 12, 4, 16, 53, 8, tzinfo=UTC)
    assert from_iso(None) is None
    assert salary_range(0, 0, "USD") == ""
    assert salary_range(50000, 50000, "USD") == "USD 50,000"
    assert salary_range(None, 90000, "EUR", "annual") == "EUR 90,000 annual"
