"""Weekly Markdown report. Pure: takes prepared data, returns text.

Every job is listed with a link to the ad on the source that published it and the source's
name, as the sources' terms require. Reports quote only titles, companies and links, never
ad text, and stay private by default (`reports/*.md` is git-ignored).
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

from jobradar.extract.schema import JobRecord
from jobradar.extract.taxonomy import Taxonomy
from jobradar.filters import Eligibility, Status
from jobradar.match import RANK_PRIOR, Fit, GapCard
from jobradar.score import SkillDemand, annual_usd

SOURCE_NAMES = {
    "remotive": "Remotive",
    "remoteok": "Remote OK",
    "himalayas": "Himalayas",
    "weworkremotely": "We Work Remotely",
    "arbeitnow": "Arbeitnow",
    "greenhouse": "Greenhouse",
    "lever": "Lever",
    "ashby": "Ashby",
}


@dataclass(frozen=True)
class ReportJob:
    title: str
    company: str
    source: str
    url: str
    eligibility: Eligibility
    record: JobRecord
    card: GapCard
    new: bool  # first seen within the report's week


@dataclass(frozen=True)
class SourceHealth:
    label: str
    status: str
    fetched: int
    error: str | None


@dataclass(frozen=True)
class ReportData:
    day: date
    profile_name: str
    distinct_ads: int
    remote_ads: int
    target_remote: Sequence[Eligibility]  # eligibility of every remote target-role ad
    wanted: Sequence[ReportJob]  # remote, target role, open to the profile
    missing: Sequence[SkillDemand]
    health: Sequence[SourceHealth]
    accept: Sequence[str]


def _pct(part: int, whole: int) -> str:
    return f"{part / whole:.0%}" if whole else "n/a"


def _cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ").strip()


def _salary(record: JobRecord) -> str:
    s = record.salary
    if s is None or s.min is None:
        return "not stated"
    low = f"{s.min:,.0f}"
    high = f"{s.max:,.0f}" if s.max not in (None, s.min) else ""
    return f"{s.currency or '?'} {low}{' – ' + high if high else ''} per {s.period or '?'}"


def _job_link(job: ReportJob) -> str:
    source = SOURCE_NAMES.get(job.source, job.source)
    return f"[{_cell(job.title)}]({job.url}), {_cell(job.company)} (via {source})"


def _skills(card: GapCard, fit: Fit, taxonomy: Taxonomy) -> str:
    items = []
    for gap in card.by_fit(fit):
        name = taxonomy.name(gap.skill_id) + ("" if gap.required else " (nice)")
        if gap.evidence:
            name += " " + " ".join(f"[↗]({link})" for link in gap.evidence)
        items.append(name)
    return ", ".join(items) or "—"


def _rank_key(job: ReportJob) -> tuple[float, float, str]:
    pay = annual_usd(job.record.salary)
    return (-job.card.rank_score, -(pay or 0.0), job.title)


def render(data: ReportData, taxonomy: Taxonomy, top_skills: int = 20, top_jobs: int = 15) -> str:
    target = len(data.target_remote)
    statuses = Counter(e.status for e in data.target_remote)
    scopes = Counter((e.status, e.scope) for e in data.target_remote)
    new = [j for j in data.wanted if j.new]
    out = [
        f"# Job Radar weekly report: {data.day.isoformat()}",
        "",
        f"Profile: `{data.profile_name}`. Ads seen in the last 14 days; each job links to the "
        "source that published it.",
        "",
        "## Summary",
        "",
        f"- {data.distinct_ads} distinct ads, {data.remote_ads} remote.",
        f"- {target} remote ads for target roles; **{len(data.wanted)} open to you** "
        f"({_pct(len(data.wanted), target)}; accepted: {', '.join(data.accept)}).",
        f"- {statuses[Status.RESTRICTED]} restricted ({_pct(statuses[Status.RESTRICTED], target)}),"
        f" {statuses[Status.UNKNOWN]} with no eligibility information.",
        f"- {len(new)} of the open ones are new this week.",
        "",
        "## Eligibility of remote target-role ads",
        "",
        "| Status | Scope | Ads | Share |",
        "|---|---|---:|---:|",
        *(
            f"| {status.value} | {scope} | {n} | {_pct(n, target)} |"
            for (status, scope), n in sorted(scopes.items(), key=lambda kv: (kv[0][0], -kv[1]))
        ),
        "",
        f"## Top {top_skills} skills to build",
        "",
        "Score = (ads requiring it + 0.5 × ads listing it as nice to have) × pay factor, over the "
        "ads open to you. Pay factor = median USD salary of those ads ÷ median of all, within "
        "0.5–2, and 1 with fewer than 3 USD salaries.",
        "",
        "| # | Skill | Your level | Required in | Nice in | Median USD/yr | Score |",
        "|---:|---|---|---:|---:|---:|---:|",
        *(
            f"| {i} | {taxonomy.name(d.skill_id)} | {d.level.value} | {d.required_in} | "
            f"{d.nice_in} | {f'{d.median_usd:,.0f}' if d.median_usd else '—'} | {d.score:.1f} |"
            for i, d in enumerate(data.missing[:top_skills], start=1)
        ),
        "",
        f"## Best-matching open roles (top {top_jobs})",
        "",
        "Ranked by your match discounted for ads that name few skills "
        f"(covered weight ÷ (asked weight + {RANK_PRIOR:g})), then by USD salary.",
        "",
    ]
    ranked = sorted(data.wanted, key=_rank_key)
    for job in ranked[:top_jobs]:
        english = {True: "ok", False: "below the level asked", None: "no level stated"}[
            job.card.english_ok
        ]
        out += [
            f"### {_job_link(job)}",
            "",
            f"Match {job.card.match:.0%} of {len(job.card.skills)} skills · "
            f"eligibility: {job.eligibility.scope} · salary: "
            f"{_salary(job.record)} · English: {job.record.english or '—'} ({english})"
            + (" · **new**" if job.new else ""),
            "",
            f"- Have: {_skills(job.card, Fit.HAVE, taxonomy)}",
            f"- Partial: {_skills(job.card, Fit.PARTIAL, taxonomy)}",
            f"- Missing: {_skills(job.card, Fit.MISSING, taxonomy)}",
            "",
        ]
    out += ["## New this week", ""]
    out += [f"- {_job_link(j)} · {j.eligibility.scope}" for j in new] or ["- none"]
    out += [
        "",
        "## Fetch health",
        "",
        "| Source | Status | Fetched | Error |",
        "|---|---|---:|---|",
        *(
            f"| {h.label} | {h.status} | {h.fetched} | {_cell(h.error or '')} |"
            for h in data.health
        ),
        "",
    ]
    return "\n".join(out)
