"""Extraction against a real store: version conflicts and re-extraction of changed ads."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

import pytest

from jobradar.cli import main
from jobradar.extract.rules import EXTRACTOR
from jobradar.extract.schema import JobRecord
from jobradar.pipeline import extract_pending
from jobradar.store import (
    VersionConflict,
    ingest,
    load_extractions,
    pending_extractions,
    save_extraction,
)
from tests.conftest import T0, Opener, make_job
from tests.unit.test_rules import TAXONOMY


def test_an_extraction_of_an_ad_that_changed_meanwhile_is_rejected(open_db: Opener) -> None:
    reader, fetcher = open_db(), open_db()
    ingest(fetcher, [make_job(description_html="<p>Python</p>")])
    row = pending_extractions(reader, EXTRACTOR)[0]  # extractor reads version 1 ...
    later = make_job(description_html="<p>Python, Spark</p>", fetched_at=T0 + timedelta(days=1))
    ingest(fetcher, [later])  # ... a concurrent fetch stores version 2 ...
    with pytest.raises(VersionConflict, match="version 2, extraction is for 1"):
        save_extraction(reader, row["id"], row["version"], EXTRACTOR, JobRecord())
    # ... and nothing stale was stored: the job is still pending, now at version 2.
    assert load_extractions(reader, EXTRACTOR) == {}
    assert [r["version"] for r in pending_extractions(reader, EXTRACTOR)] == [2]


def test_extraction_runs_once_per_version(open_db: Opener) -> None:
    conn = open_db()
    ingest(conn, [make_job(description_html="<p>Requirements:</p><ul><li>Python</li></ul>")])
    assert extract_pending(conn, TAXONOMY).extracted == 1
    assert extract_pending(conn, TAXONOMY).extracted == 0  # nothing new
    changed = make_job(
        description_html="<p>Requirements:</p><ul><li>Python and Airflow</li></ul>",
        fetched_at=T0 + timedelta(days=7),
    )
    ingest(conn, [changed])
    assert extract_pending(conn, TAXONOMY).extracted == 1
    (record,) = load_extractions(conn, EXTRACTOR).values()
    assert record.required_skills == {"python", "airflow"}


def test_duplicates_are_not_extracted(open_db: Opener) -> None:
    conn = open_db()
    ingest(conn, [make_job(source="a"), make_job(source="b")])  # same posting, two sources
    assert len(pending_extractions(conn, EXTRACTOR)) == 1


def test_saving_for_a_missing_job_fails(open_db: Opener) -> None:
    with pytest.raises(KeyError):
        save_extraction(open_db(), 999, 1, EXTRACTOR, JobRecord())


def test_cli_extract(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("JOBRADAR_DB", str(tmp_path / "store.sqlite3"))
    monkeypatch.setenv("JOBRADAR_CONFIG_DIR", str(Path(__file__).parents[2] / "config"))
    jsonl = tmp_path / "jobs.jsonl"
    jsonl.write_text(make_job().model_dump_json() + "\n", encoding="utf-8")
    assert main(["ingest-file", str(jsonl), "--source", "test"]) == 0
    assert main(["extract"]) == 0
    assert "1 ads extracted, 0 skipped" in capsys.readouterr().out


def test_a_changed_taxonomy_makes_stored_extractions_pending_again(open_db: Opener) -> None:
    from jobradar.extract.taxonomy import parse_taxonomy

    conn = open_db()
    ingest(conn, [make_job(description_html="<p>Python and Airflow</p>")])
    small = parse_taxonomy({"skills": {"python": {"name": "Python", "synonyms": ["python"]}}})
    assert extract_pending(conn, small).extracted == 1
    assert extract_pending(conn, small).extracted == 0
    assert extract_pending(conn, TAXONOMY).extracted == 1  # new fingerprint: recomputed
    (record,) = load_extractions(conn, EXTRACTOR).values()
    assert "airflow" in record.required_skills
