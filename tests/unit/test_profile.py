from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from jobradar.profile import Level, Profile, load_profile

CONFIG = Path(__file__).parents[2] / "config"


def test_the_example_profile_loads_when_there_is_no_real_one(tmp_path: Path) -> None:
    (tmp_path / "profile.example.yaml").write_text(
        (CONFIG / "profile.example.yaml").read_text(encoding="utf-8"), encoding="utf-8"
    )
    profile, path = load_profile(tmp_path)
    assert path.name == "profile.example.yaml"
    assert profile.level("weibull") is Level.STRONG
    assert profile.level("airflow") is Level.NONE
    assert profile.level("never-listed") is Level.NONE
    assert profile.evidence("weibull")[0].startswith("https://")
    assert "brazil" in profile.eligibility.accept


def test_the_real_profile_wins_over_the_example(tmp_path: Path) -> None:
    (tmp_path / "profile.example.yaml").write_text("english: B1\n", encoding="utf-8")
    (tmp_path / "profile.yaml").write_text("english: c1\n", encoding="utf-8")
    profile, path = load_profile(tmp_path)
    assert (path.name, profile.english) == ("profile.yaml", "C1")


@pytest.mark.parametrize(
    "bad",
    [
        {"english": "fluent"},
        {"skills": [{"id": "x", "level": "expert"}]},
        {"skills": [{"id": "x", "level": "strong", "evidence": ["my old job"]}]},
        {"skills": [{"id": "x", "level": "strong"}, {"id": "x", "level": "none"}]},
        {"unknown": 1},
    ],
)
def test_invalid_profiles_are_rejected(bad: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        Profile.model_validate(bad)
