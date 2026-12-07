"""The skills taxonomy (config/taxonomy.yaml), compiled for fast whole-word matching."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from jobradar.normalize import fold


@dataclass(frozen=True)
class Skill:
    id: str
    name: str
    category: str
    phrases: tuple[str, ...]  # folded, matched as whole words on folded text
    patterns: tuple[re.Pattern[str], ...]  # case-sensitive, matched on the original text


@dataclass(frozen=True)
class Taxonomy:
    skills: dict[str, Skill]
    # first word of each folded phrase -> (phrase, skill id): only phrases whose first word
    # occurs in a line are checked, which keeps matching fast without changing its result.
    index: dict[str, tuple[tuple[str, str], ...]] = field(default_factory=dict)
    patterned: tuple[Skill, ...] = ()
    fingerprint: str = ""  # changes whenever any skill, synonym or pattern changes

    @classmethod
    def build(cls, skills: dict[str, Skill]) -> Taxonomy:
        index: dict[str, list[tuple[str, str]]] = {}
        for skill in skills.values():
            for phrase in skill.phrases:
                index.setdefault(phrase.split()[0], []).append((phrase, skill.id))
        canonical = json.dumps(
            [
                [s.id, s.category, list(s.phrases), [p.pattern for p in s.patterns]]
                for s in skills.values()
            ]
        )
        return cls(
            skills=skills,
            index={k: tuple(v) for k, v in index.items()},
            patterned=tuple(s for s in skills.values() if s.patterns),
            fingerprint=hashlib.sha256(canonical.encode()).hexdigest()[:12],
        )

    def name(self, skill_id: str) -> str:
        skill = self.skills.get(skill_id)
        return skill.name if skill else skill_id

    def match(self, line: str) -> list[str]:
        """Skill ids mentioned in one line of text."""
        padded = f" {fold(line)} "
        found: set[str] = set()
        for token in set(padded.split()):
            for phrase, skill_id in self.index.get(token, ()):
                if skill_id not in found and f" {phrase} " in padded:
                    found.add(skill_id)
        for skill in self.patterned:
            if skill.id not in found and any(p.search(line) for p in skill.patterns):
                found.add(skill.id)
        return [skill_id for skill_id in self.skills if skill_id in found]


_ENTRY_KEYS = {"name", "category", "synonyms"}


def parse_taxonomy(data: dict[str, object]) -> Taxonomy:
    raw = data.get("skills")
    if not isinstance(raw, dict) or not raw:
        raise ValueError("taxonomy needs a non-empty `skills` mapping")
    skills: dict[str, Skill] = {}
    for skill_id, entry in raw.items():
        if not isinstance(entry, dict) or not entry.get("synonyms"):
            raise ValueError(f"skill {skill_id!r} needs name, category and synonyms")
        if unknown := set(entry) - _ENTRY_KEYS:
            # an unquoted comma in a flow-style name splits it into a stray key
            raise ValueError(f"skill {skill_id!r}: unknown keys {sorted(map(str, unknown))}")
        phrases, patterns = [], []
        for synonym in entry["synonyms"]:
            text = str(synonym)
            if text.startswith("re:"):
                patterns.append(re.compile(text[3:]))
            else:
                folded = fold(text)
                if not folded:
                    raise ValueError(f"skill {skill_id!r}: synonym {text!r} folds to nothing")
                phrases.append(folded)
        skills[str(skill_id)] = Skill(
            id=str(skill_id),
            name=str(entry.get("name", skill_id)),
            category=str(entry.get("category", "other")),
            phrases=tuple(dict.fromkeys(phrases)),
            patterns=tuple(patterns),
        )
    return Taxonomy.build(skills)


def load_taxonomy(path: Path) -> Taxonomy:
    with path.open(encoding="utf-8") as handle:
        return parse_taxonomy(yaml.safe_load(handle) or {})
