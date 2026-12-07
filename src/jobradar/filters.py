"""Pure filters: is an ad remote, can a Brazil-based candidate apply, is it a target role.

Eligibility reads two places. The location field is where boards put the hiring region
("US Only", "LATAM, Europe, USA", a Himalayas country list). The description is read only for
residency and work-authorisation phrases ("must reside in the US", "authorised to work in the
EU"), because a "Worldwide" badge is often contradicted there and the restriction wins.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum

from jobradar.normalize import fold


class Status(StrEnum):
    ELIGIBLE = "eligible"
    RESTRICTED = "restricted"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class Eligibility:
    status: Status
    scope: str  # anywhere, latam, americas, brazil, us, eu, ... or unknown
    evidence: str  # the phrase that decided it


# Folded phrases -> scope. Order matters only for the evidence reported.
_OPEN_SCOPES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("brazil", ("brazil", "brasil")),
    (
        "latam",
        ("latam", "latin america", "south america", "lat am", "america latina", "americas latam"),
    ),
    ("americas", ("americas", "western hemisphere")),
    (
        "anywhere",
        (
            "anywhere",
            "worldwide",
            "world wide",
            "global",
            "globally",
            "any location",
            "any country",
            "fully distributed",
        ),
    ),
)
_RESTRICTED_SCOPES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("us", ("us", "usa", "u s", "u s a", "united states", "us only", "usa only")),
    ("canada", ("canada",)),
    ("north_america", ("north america",)),
    ("uk", ("uk", "united kingdom", "great britain", "england")),
    ("eu", ("eu", "european union", "eea")),
    ("europe", ("europe", "european", "cet", "cest")),
    ("emea", ("emea",)),
    ("apac", ("apac", "asia", "asia pacific", "oceania", "australia", "new zealand")),
    (
        "countries",
        (
            "germany",
            "france",
            "spain",
            "portugal",
            "netherlands",
            "poland",
            "ireland",
            "italy",
            "sweden",
            "switzerland",
            "austria",
            "belgium",
            "denmark",
            "norway",
            "finland",
            "romania",
            "ukraine",
            "israel",
            "india",
            "philippines",
            "pakistan",
            "japan",
            "singapore",
            "mexico",
            "argentina",
            "colombia",
            "chile",
            "peru",
            "uruguay",
            "costa rica",
            "south africa",
            "nigeria",
            "kenya",
            "egypt",
            "turkey",
            "united arab emirates",
            "uae",
            "toronto",
            "london",
            "berlin",
            "new york",
            "san francisco",
        ),
    ),
)

# Description phrases that limit who can be hired, whatever the location badge says.
_RESIDENCY = re.compile(
    r"\b(?:must|should|need to|required to|have to)\s+(?:be\s+)?"
    r"(?:reside|residing|live|living|located|based|currently located|currently based)"
    r"\s+(?:in|within)\s+(?:the\s+)?(?P<where>[a-z. ]{2,40}?)(?=\s*(?:[.,;:()\n]|and |or |$))"
    r"|\b(?:legally\s+)?(?:authori[sz]ed|eligible|permitted|able)\s+to\s+work\s+(?:in|within|for)"
    r"\s+(?:the\s+)?(?P<auth>[a-z. ]{2,40}?)(?=\s*(?:[.,;:()\n]|without|and |or |$))"
    r"|\b(?P<citizen>us citizens?(?:hip)?|u\.s\. citizens?(?:hip)?|security clearance)\b",
    re.IGNORECASE,
)

_REMOTE_WORD = re.compile(r"\b(?:remote|anywhere|worldwide|distributed|work from home|wfh)\b", re.I)
_NOT_REMOTE_TOKENS = frozenset({"hybrid", "onsite", "on site", "on-site", "in office", "office"})
# Boards that list remote jobs only.
REMOTE_BOARDS = frozenset({"remotive", "remoteok", "himalayas", "weworkremotely"})


def _padded(text: str) -> str:
    return f" {fold(text)} "


def _scopes_in(text: str, table: tuple[tuple[str, tuple[str, ...]], ...]) -> list[str]:
    padded = _padded(text)
    return [scope for scope, phrases in table if any(f" {p} " in padded for p in phrases)]


def is_remote(source: str, location: str) -> bool:
    """Remote boards are remote by definition. ATS boards say it in the location: a
    workplace token ("Hybrid", "onsite") is authoritative over a generic "Remote" flag."""
    if source in REMOTE_BOARDS:
        return True
    tokens = {fold(t) for t in re.split("[;,/|()\\-\u2013]", location) if t.strip()}
    if tokens & {fold(t) for t in _NOT_REMOTE_TOKENS}:
        return False
    return bool(_REMOTE_WORD.search(location))


def residency_restrictions(description: str) -> list[str]:
    """Places a description requires the candidate to live in or be authorised to work in."""
    found = []
    for match in _RESIDENCY.finditer(description):
        if match.group("citizen"):
            found.append("us")
            continue
        where = match.group("where") or match.group("auth") or ""
        open_scopes = _scopes_in(where, _OPEN_SCOPES)
        if open_scopes:
            continue  # "must be based in Latin America" is not a restriction for us
        found.extend(_scopes_in(where, _RESTRICTED_SCOPES) or ["countries"])
    return list(dict.fromkeys(found))


def classify_eligibility(location: str, description: str = "") -> Eligibility:
    """Can a candidate living in Brazil apply? See the module docstring for the rules."""
    open_scopes = _scopes_in(location, _OPEN_SCOPES)
    restricted = _scopes_in(location, _RESTRICTED_SCOPES)
    residency = residency_restrictions(description)

    # Brazil or Latin America named in the location: eligible even next to other regions
    # ("LATAM, Europe, USA").
    for scope in ("brazil", "latam"):
        if scope in open_scopes:
            return Eligibility(Status.ELIGIBLE, scope, location)
    if residency:
        return Eligibility(Status.RESTRICTED, residency[0], "description: " + residency[0])
    if "americas" in open_scopes:
        return Eligibility(Status.ELIGIBLE, "americas", location)
    if "anywhere" in open_scopes and not restricted:
        return Eligibility(Status.ELIGIBLE, "anywhere", location)
    if restricted:
        return Eligibility(Status.RESTRICTED, restricted[0], location)
    if "anywhere" in open_scopes:
        return Eligibility(Status.ELIGIBLE, "anywhere", location)
    return Eligibility(Status.UNKNOWN, "unknown", location)


def is_target_role(title: str, include: Iterable[str], exclude: Iterable[str]) -> bool:
    """The title contains an `include` phrase and no `exclude` phrase (whole words)."""
    padded = _padded(title)
    if any(f" {fold(p)} " in padded for p in exclude):
        return False
    return any(f" {fold(p)} " in padded for p in include)


def accepts(eligibility: Eligibility, accepted_scopes: Iterable[str]) -> bool:
    """Whether the owner's profile accepts this eligibility (profile.yaml `eligibility.accept`)."""
    return eligibility.status is Status.ELIGIBLE and eligibility.scope in set(accepted_scopes)


@dataclass(frozen=True)
class JobFlags:
    remote: bool
    target: bool
    eligibility: Eligibility


def classify(
    source: str,
    title: str,
    location: str,
    description_text: str,
    include: Iterable[str],
    exclude: Iterable[str],
) -> JobFlags:
    return JobFlags(
        remote=is_remote(source, location),
        target=is_target_role(title, include, exclude),
        eligibility=classify_eligibility(location, description_text),
    )
