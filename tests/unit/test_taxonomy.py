from __future__ import annotations

import pytest

from jobradar.extract.taxonomy import parse_taxonomy
from tests.unit.test_rules import TAXONOMY


def test_the_committed_taxonomy_has_unique_folded_synonyms_per_skill() -> None:
    assert len(TAXONOMY.skills) >= 80
    owners: dict[str, str] = {}
    for skill in TAXONOMY.skills.values():
        for phrase in skill.phrases:
            assert owners.setdefault(phrase, skill.id) == skill.id, (
                f"{phrase!r} belongs to {owners[phrase]} and {skill.id}"
            )
    assert TAXONOMY.name("weibull") == "Weibull / life data analysis"
    assert TAXONOMY.name("unknown-id") == "unknown-id"
    assert TAXONOMY.name("streamlit") == "Dashboards (Streamlit, Dash)"


@pytest.mark.parametrize(
    "data",
    [
        {},
        {"skills": {}},
        {"skills": {"x": {"name": "X"}}},
        {"skills": {"x": {"name": "X", "synonyms": ["!!!"]}}},
        # `{name: Dashboards (Streamlit, Dash), ...}` unquoted: "Dash)" becomes a stray key
        {"skills": {"x": {"name": "Dashboards (Streamlit", "Dash)": None, "synonyms": ["x"]}}},
    ],
)
def test_invalid_taxonomies_are_rejected(data: dict[str, object]) -> None:
    with pytest.raises(ValueError):
        parse_taxonomy(data)
