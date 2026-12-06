import json
import logging
from datetime import datetime
from pathlib import Path

import pytest
from pydantic import ValidationError

from jobradar import logs
from jobradar.settings import Settings
from tests.conftest import make_job


def test_raw_job_rejects_naive_timestamps_and_empty_identity() -> None:
    with pytest.raises(ValidationError, match="timezone-aware"):
        make_job(fetched_at=datetime(2026, 1, 1))
    with pytest.raises(ValidationError):
        make_job(source_id="")
    with pytest.raises(ValidationError):
        make_job(unknown_field="x")


def test_raw_job_is_immutable() -> None:
    job = make_job()
    with pytest.raises(ValidationError):
        job.title = "changed"  # type: ignore[misc]


def test_settings_defaults_and_overrides() -> None:
    assert Settings.from_env({}) == Settings(Path("data/jobradar.sqlite3"), Path("config"), "INFO")
    custom = Settings.from_env({"JOBRADAR_DB": "/tmp/x.db", "JOBRADAR_LOG_LEVEL": "DEBUG"})
    assert custom.db_path == Path("/tmp/x.db")
    assert custom.log_level == "DEBUG"


def test_json_log_lines_carry_version_and_extra_fields() -> None:
    record = logging.LogRecord("jobradar.x", logging.INFO, __file__, 1, "run %s", ("ok",), None)
    record.run_id = 7
    line = json.loads(logs.JsonFormatter().format(record))
    assert line["msg"] == "run ok"
    assert line["run_id"] == 7
    assert line["level"] == "INFO"
    assert "version" in line
