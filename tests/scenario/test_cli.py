from __future__ import annotations

import json
from pathlib import Path

import pytest

from jobradar.cli import main
from tests.conftest import make_job


@pytest.fixture
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("JOBRADAR_DB", str(tmp_path / "store.sqlite3"))
    return tmp_path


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
    assert "schema version 1" in out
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
