"""Rule-based extraction: taxonomy matching plus regular expressions. Pure functions.

An ad's text (from `normalize.html_to_text`, one paragraph or bullet per line) is read line by
line. Each line takes the mode of the heading above it:
- REQUIRED: requirement, qualification and responsibility sections, and text before any
  heading;
- NICE: "nice to have", "bonus", "preferred" sections;
- IGNORE: benefits, perks, "about us", equal-opportunity statements.
A line inside a REQUIRED section that says "a plus" or "preferred" is NICE on its own, and a
line with a negation ("not required", "no experience needed") contributes no skills.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable
from enum import Enum
from functools import lru_cache

from jobradar.extract.schema import JobRecord, Requirement, Salary
from jobradar.extract.taxonomy import Taxonomy
from jobradar.normalize import fold

EXTRACTOR = "rules"
# Bump when the logic in this module changes so stored extractions are recomputed; taxonomy
# changes are picked up through its fingerprint (see `version`).
RULES_VERSION = 2


def version(taxonomy: Taxonomy) -> str:
    return f"{RULES_VERSION}+{taxonomy.fingerprint}"


class Mode(Enum):
    INTRO = "intro"  # before the first heading: read as required, except domain skills
    REQUIRED = "required"
    NICE = "nice"
    IGNORE = "ignore"


_REQUIRED_MODES = frozenset({Mode.INTRO, Mode.REQUIRED})

_NICE_HEADINGS = (
    "nice to have",
    "nice to haves",
    "bonus",
    "bonus points",
    "preferred",
    "pluses",
    "plus",
    "extra credit",
    "would be great",
    "desirable",
    "good to have",
    "even better",
    "diferencial",
    "diferenciais",
    "desejavel",
    "desejaveis",
)
_IGNORE_HEADINGS = (
    "benefits",
    "perks",
    "what we offer",
    "we offer",
    "about us",
    "about the company",
    "who we are",
    "our values",
    "why join",
    "why work",
    "life at",
    "equal opportunity",
    "eeo",
    "diversity",
    "beneficios",
    "sobre nos",
    "how to apply",
    "hiring process",
    "interview process",
)
_NICE_LINE = re.compile(
    r"\b(?:nice to have|(?:is |would be )?a (?:big )?plus|bonus|preferred|ideally|desirable|"
    r"good to have|would be great|not required but|is helpful|diferencial)\b",
    re.IGNORECASE,
)
_NEGATION = re.compile(
    r"\b(?:not required|not necessary|no need|(?:don'?t|do not|doesn'?t|does not) "
    r"(?:need|require)|no (?:prior |previous )?(?:[\w+#.\-]+ ){0,3}(?:experience|knowledge)"
    r"\b.*\b(?:required|needed|necessary|expected))",
    re.IGNORECASE,
)

_YEARS = re.compile(
    r"(?<![\d.])(\d{1,2})\s*\+?\s*(?:(?:-|\u2013|to|a)\s*\d{1,2}\s*\+?\s*)?"
    r"(?:years?|yrs?|anos?)\b",
    re.IGNORECASE,
)
_EXPERIENCE_WORD = re.compile(r"experi|exp\b|track record|background", re.IGNORECASE)

_DEGREE_LEVELS = (
    ("phd", re.compile(r"\b(?:ph\.?\s?d|doctorate|doctoral|doutorado)\b", re.I)),
    ("master", re.compile(r"\b(?:master'?s?|m\.?sc?\.?|ms degree|mestrado)\b", re.I)),
    (
        "bachelor",
        re.compile(
            r"\b(?:bachelor'?s?|b\.?sc?\.?|b\.?a\.|undergraduate|(?:university|college) degree|"
            r"degree in|graduacao|ensino superior|bs/ms|bs or ms)\b",
            re.I,
        ),
    ),
)
_DEGREE_ORDER = {"bachelor": 0, "master": 1, "phd": 2}

_ENGLISH_WORD = re.compile(r"\b(?:english|ingles|inglês)\b", re.IGNORECASE)
_CEFR = re.compile(r"\b([ABC][12])\b")
_ENGLISH_LEVELS = (
    ("C2", re.compile(r"\bnative|bilingual|mother tongue", re.I)),
    (
        "C1",
        re.compile(
            r"\bfluen|advanced|avancado|excellent|proficien|professional working|full professional|"
            r"strong (?:written|verbal|spoken|command|communication)|business[- ]level",
            re.I,
        ),
    ),
    (
        "B2",
        re.compile(
            r"\bupper[- ]intermediate|good (?:written|spoken|command)|working knowledge", re.I
        ),
    ),
    ("B1", re.compile(r"\bintermediate|conversational|intermediario|basic", re.I)),
)

_CURRENCY_SYMBOLS = {
    "R$": "BRL",
    "US$": "USD",
    "C$": "CAD",
    "CA$": "CAD",
    "A$": "AUD",
    "$": "USD",
    "€": "EUR",
    "£": "GBP",
}
_CODES = ("USD", "EUR", "GBP", "BRL", "CAD", "AUD", "CHF", "MXN")
_CUR = r"(?P<{name}>R\$|US\$|CA?\$|A\$|\$|€|£|USD|EUR|GBP|BRL|CAD|AUD|CHF|MXN)"
_AMOUNT = r"(?P<{name}>\d{{1,3}}(?:[,.\s]\d{{3}})+|\d+(?:\.\d+)?)\s*(?P<{k}>[kK])?"
_SALARY = re.compile(
    _CUR.format(name="cur1")
    + r"\s*"
    + _AMOUNT.format(name="low", k="k1")
    + r"(?!\s*(?:[mMbB]\b|million|billion|bn\b))"
    + r"(?:\s*(?:-|\u2013|\u2014|to|a|até)\s*"
    + r"(?:"
    + _CUR.format(name="cur2")
    + r"\s*)?"
    + _AMOUNT.format(name="high", k="k2")
    + r")?"
    + r"(?:\s*(?P<code>USD|EUR|GBP|BRL|CAD|AUD|CHF|MXN))?"
    + r"(?:\s*(?:/|per|an?|por)?\s*(?P<period>year|yr|annum|annual|annually|month|mo|monthly|"
    + r"hour|hr|hourly|ano|mes|mês|hora))?",
    re.IGNORECASE,
)
_PERIODS = {
    "year": "year",
    "yr": "year",
    "annum": "year",
    "annual": "year",
    "annually": "year",
    "ano": "year",
    "month": "month",
    "mo": "month",
    "monthly": "month",
    "mes": "month",
    "mês": "month",
    "hour": "hour",
    "hr": "hour",
    "hourly": "hour",
    "hora": "hour",
}

_TZ_OFFSET = re.compile(r"\b(?:UTC|GMT)\s*([+\-\u2212])\s*(\d{1,2})(?::?(\d{2}))?\b", re.IGNORECASE)
_TZ_CONTEXT = re.compile(r"time ?zones?|overlap|working hours|business hours|fuso", re.IGNORECASE)
_TZ_ABBREVIATIONS = re.compile(r"\b(EST|EDT|CST|CDT|MST|PST|PDT|ET|PT|CT|CET|CEST|BRT|ART)\b")
_TZ_REGIONS = re.compile(
    r"\b(US|U\.S\.|American|European|EU|UK|LATAM|Americas|EMEA|APAC|Brazil(?:ian)?|"
    r"Pacific|Eastern|Central)\s+(?:time ?zones?|hours|business hours)",
    re.IGNORECASE,
)

_SENIORITY = (
    ("manager", ("manager", "head of", "director", "vp", "gerente", "coordenador")),
    ("principal", ("principal",)),
    ("staff", ("staff",)),
    ("lead", ("lead", "tech lead", "lider", "team lead")),
    ("senior", ("senior", "sr", "iii", "especialista")),
    ("mid", ("mid", "mid level", "intermediate", "pleno", "pl", "ii")),
    ("junior", ("junior", "jr", "entry level", "graduate", "associate")),
    ("intern", ("intern", "internship", "estagio", "estagiario", "trainee")),
)


_REQUIRED_HEADINGS = (
    "requirements",
    "required",
    "qualifications",
    "minimum qualifications",
    "basic qualifications",
    "responsibilities",
    "key responsibilities",
    "what you ll do",
    "what you will do",
    "what you bring",
    "what we re looking for",
    "what we are looking for",
    "who you are",
    "about you",
    "about the role",
    "the role",
    "you have",
    "you ll have",
    "must have",
    "must haves",
    "skills",
    "required skills",
    "skills and experience",
    "experience",
    "your profile",
    "your experience",
    "requisitos",
    "responsabilidades",
    "o que buscamos",
)


def _heading_mode(candidate: str, has_colon: bool) -> Mode | None:
    """The mode a heading switches to, or None if `candidate` is not a heading.

    A heading starts with a known heading phrase, has at most 6 words and no digits;
    "Experience with Spark" is content, "Experience" or "Experience:" is a heading.
    """
    folded = fold(candidate)
    words = folded.split()
    if not words or len(words) > 6 or re.search(r"\d", candidate):
        return None

    def starts(phrases: tuple[str, ...]) -> bool:
        return any(
            folded == p or (folded.startswith(p + " ") and (has_colon or len(words) <= 4))
            for p in phrases
        )

    if starts(_NICE_HEADINGS) or "nice to have" in folded or "preferred" in words:
        return Mode.NICE
    if starts(_IGNORE_HEADINGS):
        return Mode.IGNORE
    exact_required = folded in _REQUIRED_HEADINGS
    if exact_required or (starts(_REQUIRED_HEADINGS) and has_colon):
        return Mode.REQUIRED
    if has_colon and len(candidate) <= 60:
        return Mode.REQUIRED  # any other "Something:" heading starts a neutral section
    return None


@lru_cache(maxsize=16)
def _modes(text: str) -> tuple[tuple[str, Mode], ...]:
    """Each content line with the mode it is read in; heading lines are consumed.
    Cached because every field extractor walks the same lines."""
    mode = Mode.INTRO
    lines: list[tuple[str, Mode]] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if not line.startswith("- "):
            head, colon, rest = line.partition(":")
            heading = _heading_mode(head, has_colon=bool(colon)) if len(head) <= 60 else None
            if heading is not None:
                mode = heading
                if not rest.strip():
                    continue
                line = rest.strip()  # "Nice to have: Airflow, dbt" -> content in NICE mode
        line_mode = mode
        if mode in _REQUIRED_MODES and _NICE_LINE.search(line):
            line_mode = Mode.NICE
        lines.append((line, line_mode))
    return tuple(lines)


def extract_skills(text: str, taxonomy: Taxonomy) -> tuple[Requirement, ...]:
    """Skills per line. The company introduction (text before the first heading) still
    names tools the job uses, but its industries ("we serve manufacturing and healthcare")
    are not requirements, so domain skills are only read from sections."""
    found: dict[str, Requirement] = {}
    for line, mode in _modes(text):
        if mode is Mode.IGNORE or _NEGATION.search(line):
            continue
        required = mode in _REQUIRED_MODES
        for skill_id in taxonomy.match(line):
            if mode is Mode.INTRO and taxonomy.skills[skill_id].category == "domain":
                continue
            current = found.get(skill_id)
            if current is None or (required and not current.required):
                found[skill_id] = Requirement(
                    skill_id=skill_id, required=required, evidence=line.strip()[:300]
                )
    return tuple(sorted(found.values(), key=lambda r: (not r.required, r.skill_id)))


def extract_years(text: str) -> int | None:
    """Minimum years of experience asked for: the largest lower bound on a required line
    that talks about experience ("5+ years of experience; 2+ years with Spark" gives 5)."""
    best: int | None = None
    for line, mode in _modes(text):
        if mode not in _REQUIRED_MODES or not _EXPERIENCE_WORD.search(line):
            continue
        for match in _YEARS.finditer(line):
            years = int(match.group(1))
            if 0 < years <= 20:
                best = years if best is None else max(best, years)
    return best


def extract_degree(text: str) -> str | None:
    """The lowest degree level a required line accepts ("Bachelor's or Master's" gives
    bachelor)."""
    levels: list[str] = []
    for line, mode in _modes(text):
        if mode not in _REQUIRED_MODES or not re.search(
            r"degree|diploma|graduat|bachelor|master|ph\.?\s?d|bs|ms|formacao|gradua", line, re.I
        ):
            continue
        levels.extend(level for level, pattern in _DEGREE_LEVELS if pattern.search(line))
    return min(levels, key=_DEGREE_ORDER.__getitem__) if levels else None


def extract_english(text: str) -> str | None:
    for line, mode in _modes(text):
        if mode is Mode.IGNORE or not _ENGLISH_WORD.search(line):
            continue
        cefr = _CEFR.search(line)
        if cefr:
            return cefr.group(1).upper()
        folded = fold(line)
        for level, pattern in _ENGLISH_LEVELS:
            if pattern.search(line) or pattern.search(folded):
                return level
    return None


def _amount(number: str | None, k: str | None) -> float | None:
    if number is None:
        return None
    if re.fullmatch(r"\d{1,3}(?:[,.\s]\d{3})+", number):
        value = float(re.sub(r"\D", "", number))
    else:
        value = float(number)
    return value * 1000 if k else value


def parse_salary(text: str) -> Salary | None:
    """First salary range in the text, with ISO currency and a period (stated, or inferred
    from magnitude: ≥ 15,000 per year, ≥ 1,000 per month, otherwise per hour)."""
    for match in _SALARY.finditer(text):
        low = _amount(match.group("low"), match.group("k1"))
        high = _amount(match.group("high"), match.group("k2") or match.group("k1"))
        if low is None or low < 10:
            continue
        symbol = match.group("cur1")
        currency = _CURRENCY_SYMBOLS.get(symbol.upper() if symbol[0].isalpha() else symbol)
        if symbol.upper() in _CODES:
            currency = symbol.upper()
        code = match.group("code")
        if code and symbol == "$":
            currency = code.upper()  # "$80k-100k CAD"
        top = high or low
        period_word = (match.group("period") or "").lower()
        period = _PERIODS.get(period_word) or (
            "year" if top >= 15_000 else "month" if top >= 1_000 else "hour"
        )
        return Salary(min=low, max=high or low, currency=currency, period=period)
    return None


def extract_timezones(text: str) -> tuple[str, ...]:
    found: list[str] = []
    for line, mode in _modes(text):
        if mode is Mode.IGNORE:
            continue
        for sign, hours, minutes in _TZ_OFFSET.findall(line):
            sign = "-" if sign in "-\u2212" else "+"
            found.append(f"UTC{sign}{int(hours)}" + (f":{minutes}" if minutes else ""))
        if _TZ_CONTEXT.search(line):
            found.extend(_TZ_ABBREVIATIONS.findall(line))
            found.extend(
                f"{m.upper() if len(m) <= 6 else m.title()} time zones".replace("U.S.", "US")
                for m in _TZ_REGIONS.findall(line)
            )
    return tuple(dict.fromkeys(found))


def extract_seniority(title: str) -> str | None:
    padded = f" {fold(title)} "
    for level, words in _SENIORITY:
        if any(f" {w} " in padded for w in words):
            return level
    return None


BOILERPLATE_MIN_ADS = 3
BOILERPLATE_MIN_CHARS = 80


def boilerplate_lines(texts: Iterable[str]) -> frozenset[str]:
    """Paragraphs a company repeats word for word across its ads ("Samsara is the pioneer
    of ..."). Long non-bullet lines found in at least 3 ads; requirement bullets are short or
    bulleted, so they are never treated as boilerplate."""
    counts: Counter[str] = Counter()
    for text in texts:
        counts.update(
            {
                line.strip()
                for line in text.splitlines()
                if len(line.strip()) >= BOILERPLATE_MIN_CHARS and not line.startswith("- ")
            }
        )
    return frozenset(line for line, n in counts.items() if n >= BOILERPLATE_MIN_ADS)


def extract(
    title: str,
    text: str,
    salary_raw: str,
    taxonomy: Taxonomy,
    boilerplate: frozenset[str] = frozenset(),
) -> JobRecord:
    if boilerplate:
        text = "\n".join(line for line in text.splitlines() if line.strip() not in boilerplate)
    salary_lines = "\n".join(
        line
        for line, mode in _modes(text)
        if re.search(r"[$€£]|salary|compensation|pay|usd|eur|brl|range|remunera", line, re.I)
    )
    return JobRecord(
        requirements=extract_skills(text, taxonomy),
        years_min=extract_years(text),
        degree=extract_degree(text),
        english=extract_english(text),
        salary=parse_salary(salary_raw) or parse_salary(salary_lines),
        timezones=extract_timezones(text),
        seniority=extract_seniority(title),
    )
