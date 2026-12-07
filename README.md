# Job Radar

Weekly remote job ads from sources that allow automated access, filtered to the ones a
Brazil-based candidate can apply to, with the required skills extracted and compared against a
skills profile to report the gaps.

Status: under construction. See [the plan](JR-01-job-radar-PLAN.md).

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
| Run log per source and JSON logs carrying the release version | `runs` table, `src/jobradar/logs.py`, `jobradar status` |
| Rollback: expand-only migrations, tagged releases, per-source off switch | `docs/RUNBOOK.md` |
