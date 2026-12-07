from __future__ import annotations

import json
import shutil
from datetime import UTC, datetime
from pathlib import Path

import pytest

from jobradar.cli import main
from jobradar.store import MIGRATIONS
from tests.conftest import make_job


@pytest.fixture
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("JOBRADAR_DB", str(tmp_path / "store.sqlite3"))
    return tmp_path


@pytest.fixture
def repo_config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The repo's config without the owner's private profile.yaml (the example is used)."""
    config = tmp_path / "config"
    shutil.copytree(
        Path(__file__).parents[2] / "config", config, ignore=shutil.ignore_patterns("profile.yaml")
    )
    monkeypatch.setenv("JOBRADAR_CONFIG_DIR", str(config))
    return config


def _write_jsonl(path: Path, n: int, source: str = "test") -> Path:
    lines = [
        make_job(source=source, source_id=str(i), title=f"Role {i}").model_dump_json()
        for i in range(n)
    ]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def test_init_ingest_twice_and_status(env: Path, capsys: pytest.CaptureFixture[str]) -> None:
    jsonl = _write_jsonl(env / "jobs.jsonl", 3)
    assert main(["init"]) == 0
    assert main(["ingest-file", str(jsonl), "--source", "test"]) == 0
    assert main(["ingest-file", str(jsonl), "--source", "test"]) == 0
    assert main(["status"]) == 0
    out = capsys.readouterr().out
    assert f"schema version {len(MIGRATIONS)}" in out
    assert "test: 3 read, 3 new, 0 updated, 0 unchanged, 0 stale" in out
    assert "test: 3 read, 0 new, 0 updated, 3 unchanged, 0 stale" in out
    assert "jobs: 3 (0 cross-source duplicates)" in out


def test_ingest_file_with_records_from_another_source_fails_and_stores_nothing(
    env: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    jsonl = _write_jsonl(env / "jobs.jsonl", 2, source="other")
    assert main(["ingest-file", str(jsonl), "--source", "test"]) == 1
    assert "failed: ValueError" in capsys.readouterr().err
    assert main(["status"]) == 0
    assert "jobs: 0" in capsys.readouterr().out


def test_ingest_file_rejects_invalid_records(env: Path, capsys: pytest.CaptureFixture[str]) -> None:
    bad = env / "bad.jsonl"
    bad.write_text(json.dumps({"source_id": "1"}) + "\n", encoding="utf-8")
    assert main(["ingest-file", str(bad), "--source", "test"]) == 1
    assert "ValidationError" in capsys.readouterr().err


def test_filter_lists_only_remote_target_roles_open_to_brazil(
    env: Path, repo_config: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    jobs = [
        make_job(source_id="1", title="Reliability Data Scientist", location="LATAM"),
        make_job(source_id="2", title="Senior Data Engineer", location="US Only"),
        make_job(source_id="3", title="Site Reliability Engineer", location="Worldwide"),
        make_job(
            source_id="4",
            title="Data Engineer",
            location="Worldwide",
            description_html="<p>You must reside in the United States.</p>",
        ),
        make_job(source_id="5", title="ML Engineer", location="Remote"),
    ]
    path = env / "jobs.jsonl"
    lines = [j.model_copy(update={"source": "remotive"}).model_dump_json() for j in jobs]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    assert main(["ingest-file", str(path), "--source", "remotive"]) == 0
    capsys.readouterr()

    assert main(["filter"]) == 0
    out = capsys.readouterr().out
    assert "5 distinct ads, 5 remote, 4 target roles" in out
    assert "restricted     2  us 2" in out  # "US Only" and the residency phrase
    assert "1 target roles open to you" in out
    assert "Reliability Data Scientist" in out
    assert "Senior Data Engineer" not in out.split("open to you")[1]


def test_report_end_to_end(
    env: Path, repo_config: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ads = [
        make_job(
            source_id=str(i),
            title=f"Reliability Data Scientist {i}",
            location="LATAM",
            description_html="<p>Requirements:</p><ul><li>Python, Airflow and Weibull</li></ul>",
            salary_raw="USD 100,000 - 120,000",
            fetched_at=datetime.now(UTC),
        ).model_copy(update={"source": "remotive"})
        for i in range(3)
    ]
    path = env / "jobs.jsonl"
    path.write_text("\n".join(a.model_dump_json() for a in ads) + "\n", encoding="utf-8")
    assert main(["ingest-file", str(path), "--source", "remotive"]) == 0
    out = env / "report.md"
    assert main(["report", "--out", str(out)]) == 0
    assert "3 open target roles, top gap: Apache Airflow" in capsys.readouterr().out
    text = out.read_text(encoding="utf-8")
    assert "(via Remotive)" in text
    assert "Weibull" not in text.split("## Top 20")[1].split("## Best")[0]  # strong in profile
