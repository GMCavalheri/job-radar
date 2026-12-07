# Job Radar

Weekly remote job ads from sources that allow automated access, filtered to the ones a
Brazil-based candidate can apply to, with the required skills extracted and compared against a
skills profile to report the gaps.

**Status: v0.1** (phases 0–4 of [the plan](JR-01-job-radar-PLAN.md)): eight sources, the
eligibility filter, rule-based extraction and the weekly gap report work end to end. Next: a
hand-labelled evaluation set of 50 ads (precision and recall per field), then a local LLM
extractor compared against the rules.

## What it answers, every week

1. What do the target jobs ask for? (skills, years, degree, English level, time zone, salary)
2. What am I missing? (per job, and ranked across all jobs by demand and pay)
3. Which jobs can I apply to from Brazil? (anywhere, LATAM, Americas, Brazil vs US-only, EU-only)

On its first run (2026-12-07): 3,561 distinct ads from 32 sources and company boards, 2,329
remote, 161 remote ads for the target roles, 118 of them open to a Brazil-based candidate.

## Usage

```bash
uv sync
cp config/profile.example.yaml config/profile.yaml   # then list your skills and evidence links
uv run jobradar fetch      # all enabled sources in config/sources.yaml (1–2 minutes)
uv run jobradar report     # extraction + reports/<date>.md
uv run jobradar filter     # eligibility counts and the open target roles
uv run jobradar status     # last run per source
```

Sources, their terms and how Job Radar respects them: [docs/sources.md](docs/sources.md).
How it works and its known limits: [docs/design.md](docs/design.md). Reports stay private
(git-ignored): they list ads from sources whose terms forbid republishing.

## Engineering practices

| Practice | Where |
|---|---|
| Idempotent, atomic ingestion: running twice adds nothing; a crash midway stores nothing | `src/jobradar/store.py`, `tests/scenario/test_ingest_scenarios.py` |
| Concurrency: 8 simultaneous runs store each job exactly once (`BEGIN IMMEDIATE`, WAL) | same test file; the test fails if the lock is weakened |
| Conflict: an older snapshot never overwrites newer content | same test file |
| Unit tests (pure logic, no I/O) and scenario tests (real SQLite), 85 % coverage gate | `tests/unit`, `tests/scenario`, `pyproject.toml` |
| CI on every push: ruff, strict mypy, tests on Python 3.12 and 3.13, wheel build + smoke run, secret scan (gitleaks), dependency audit (pip-audit) | `.github/workflows/ci.yml` |
| Polite fetching: one client spaces requests per host, retries 429/5xx with backoff and `Retry-After`, uses conditional GET, and stops early when the network is down | `src/jobradar/http.py`, `tests/unit/test_http.py`, `tests/scenario/test_fetch.py` |
| Parsers tested on recorded responses (synthetic ad text), never the network | `tests/fixtures`, `tests/unit/test_sources.py` |
| Eligibility parser for a Brazil-based candidate (anywhere / LATAM / Americas / Brazil vs US-, EU-, UK-only and residency phrases), tested on real phrasings | `src/jobradar/filters.py`, `tests/unit/test_filters.py` |
| Rule-based extraction (83-skill taxonomy, required vs nice-to-have, years, degree, English, salary, time zones) with optimistic concurrency: an extraction of an ad that changed meanwhile is rejected | `src/jobradar/extract/`, `docs/design.md`, `tests/scenario/test_extract_scenarios.py` |
| Gap report with the plan's sanity checks as tests: a skill listed as strong never appears as missing, and learning a skill removes it from the gaps | `src/jobradar/match.py`, `score.py`, `report.py`, `tests/unit/test_match_score.py` |
| Run log per source and JSON logs carrying the release version | `runs` table, `src/jobradar/logs.py`, `jobradar status` |
| Rollback: expand-only migrations, tagged releases, per-source off switch | `docs/RUNBOOK.md` |
