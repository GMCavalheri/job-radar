from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from jobradar.config import SourcesConfig, load_sources_config
from jobradar.sources import build_tasks

CONFIG = Path(__file__).parents[2] / "config" / "sources.yaml"


def test_the_committed_config_loads_and_builds_one_task_per_source_and_company() -> None:
    cfg = load_sources_config(CONFIG)
    labels = [t.label for t in build_tasks(cfg)]
    watch = cfg.watchlist
    assert labels[:5] == ["remotive", "remoteok", "himalayas", "weworkremotely", "arbeitnow"]
    assert len(labels) == 5 + len(watch.greenhouse) + len(watch.lever) + len(watch.ashby)
    assert "greenhouse/augury" in labels
    assert len(set(labels)) == len(labels)


def test_a_disabled_source_builds_no_task() -> None:
    cfg = SourcesConfig.model_validate(
        {"sources": {"remoteok": {"enabled": False}, "himalayas": {"queries": []}}}
    )
    labels = [t.label for t in build_tasks(cfg)]
    assert "remoteok" not in labels
    assert "himalayas" not in labels  # nothing to search for
    assert "remotive" in labels


def test_typos_and_impolite_limits_are_rejected() -> None:
    with pytest.raises(ValidationError):
        SourcesConfig.model_validate({"sources": {"remotiv": {}}})
    with pytest.raises(ValidationError):
        SourcesConfig.model_validate({"http": {"min_interval_seconds": 0.1}})
