# CLAUDE.md

Job Radar collects remote job ads every week from sources that allow automated access, keeps
the ones a Brazil-based (later Latin America-based) candidate can apply to, extracts what each
ad requires, compares that with the owner's skills profile (`config/profile.yaml`, with
evidence links) and reports the gaps per job and ranked across all jobs.
Plan: `JR-01-job-radar-PLAN.md` (tick the phase checkboxes as phases land).

## Architecture overview
- **Flow**: `sources/*` fetch → `RawJob` (`extract/schema.py`) → `store.ingest` (SQLite) →
  `filters` (remote, eligibility, target role) → `extract/rules` (later `extract/llm`) →
  `match` (profile vs requirements) → `score` → `report`. `cli.py` is the only entry point.
- **Core operation**: `store.ingest` stores one source's batch atomically and idempotently.
  Identity is `(source, source_id)`; an unchanged ad only bumps `last_seen`; changed wording
  bumps `version`; a snapshot older than the stored content is counted as `stale` and never
  overwrites it. Cross-source duplicates are linked through `duplicate_of` (same normalised
  title + company; on the same source the text must match too).
- **Pure vs I/O**: `normalize.py`, `filters.py`, `extract/rules.py`, `match.py`, `score.py`
  and `report.render` are pure; `pipeline.py` gathers data from the store for them. HTTP lives in `sources/`, SQL in `store.py`.
- **Store**: one SQLite file (`JOBRADAR_DB`, default `data/jobradar.sqlite3`, git-ignored).
  WAL mode; every write is `BEGIN IMMEDIATE`. Migrations are the `MIGRATIONS` tuple in
  `store.py`, tracked with `PRAGMA user_version`, append-only and expand-only.
- **Run log**: every source fetch is a row in `runs` (status, counts, error). One failing
  source never stops the others (`pipeline.run_source`). `jobradar status` shows the last run
  per source. Logs are JSON lines on stderr with the release version.

## Commands
Only commands verified to work.
- `uv sync` — install (Python ≥ 3.12; CI runs 3.12 and 3.13)
- `uv run ruff check .` and `uv run ruff format --check .` — lint and format
- `uv run mypy` — strict type check of `src/`
- `uv run pytest tests/unit` — unit tests (no I/O)
- `uv run pytest --cov -W error::ResourceWarning` — all tests with the 85 % coverage gate;
  `tests/scenario` uses a real SQLite file (concurrency, partial failure, conflict)
- `uv run jobradar init | status | ingest-file PATH --source NAME`
- `uv run jobradar fetch [--only LABEL ...]` — fetch every enabled source (network; about
  1–2 minutes; exit code 1 if any source failed). Labels: `remotive`, `greenhouse/augury`, ...
- `uv run jobradar extract` — rule-based extraction for every distinct ad without a current
  extraction (about 20 s for 3,500 ads)
- `uv run jobradar report [--out PATH]` — extract what is pending, then write the weekly gap
  report to `reports/<date>.md` (git-ignored: it lists ads)
- `uv run jobradar filter [--limit N]` — remote / eligibility / target-role counts over the
  store and the target roles open to the profile's `eligibility.accept` scopes
- `uv build` — wheel and sdist; CI smoke-tests the wheel in a clean venv

## Conventions
- Files, code, docs and commit messages in English.
- Domain logic stays pure; I/O at the edges. Tests: `tests/unit` (no I/O) and
  `tests/scenario` (real SQLite file), scenario tests named after the scenario.
- All timestamps are timezone-aware UTC; `RawJob` rejects naive ones.
- A new source is a module in `src/jobradar/sources/` with `fetch() -> list[RawJob]`, a
  recorded fixture under `tests/fixtures/`, a parser test that runs on the fixture (no network
  in tests) and an entry in `docs/sources.md` (terms, attribution, rate limit).
- Sources and extractors are switched on and off in `config/sources.yaml` (the project's
  feature flags, see `docs/flags.md`); a broken source is disabled there, not deleted.

## Non-obvious gotchas
- selectolax ≥ 1.0 removed the Modest backend: import `selectolax.lexbor.LexborHTMLParser`.
- `sqlite3.connect(..., isolation_level=None)` is deliberate: Python's implicit transactions
  would start a deferred `BEGIN`, and two deferred writers deadlock on the lock upgrade
  (`database is locked`). `store.transaction()` always uses `BEGIN IMMEDIATE`; the
  concurrency scenario test fails if it is changed to plain `BEGIN`.
- `PoliteClient` is the only HTTP client; tests inject `httpx.MockTransport` and a fake
  `sleep`. `cli.make_client` is the seam the CLI tests replace.
- A run whose every attempt got no HTTP response raises `NetworkError`; three such sources in
  a row mean the network is down and `fetch_all` records the rest as skipped (a DNS outage
  once cost 8 minutes of retries). Runs left `running` by a killed process are swept to
  `failed` after an hour at the start of the next fetch.
- Remotive's public API returns only a few dozen jobs (14 on 2026-12-06), delayed 24 h.
- Eligibility (`filters.py`): Brazil or LATAM named in the location wins even next to other
  regions; otherwise a residency or work-authorisation phrase in the description wins over a
  "Worldwide" badge; a named restricted region narrows "worldwide". Remote-only boards
  (`REMOTE_BOARDS`) are remote by definition; on ATS boards a "Hybrid"/"onsite" token wins.
- WWR's `<country>` is the company HQ, not a hiring restriction: only `<region>` is used.
- `content_hash` includes location and salary (eligibility depends on them); the same-source
  repost rule compares `description_text`, because reposts differ only in location.
- Extraction design and limits: `docs/design.md`. Bump `RULES_VERSION` in
  `extract/rules.py` whenever its logic changes, or stored extractions stay stale; taxonomy
  edits are picked up automatically through its fingerprint.
- Text before the first heading is the `intro` mode: it gives technical skills but no domain
  skills (company pitches name industries). Company boilerplate repeated in 3+ ads is skipped.
- `html_to_text` ends HTML headings with ":" and joins `<li><p>` bullets; changing it changes
  every content hash, so the next fetch reports those ads as updated (harmless, expected).
- The real `config/profile.yaml` is git-ignored; without it the example profile is used and a
  warning is logged.
- Fixtures are real response structures with the ad text replaced by synthetic text (no ad
  copy, no phone numbers or emails in the repo). Remote OK's fixture keeps its mojibake.
- Python's `ResourceWarning` for an unclosed SQLite connection shows up in an unrelated
  line; tests open connections through the `open_db` fixture, which closes them.

## Never do in this repo
- Public data only; respect every source's terms, rate limits and attribution; no scraping
  of sites that forbid it (LinkedIn, Indeed, Glassdoor, anything login-protected). No
  personal data about recruiters or other candidates.
- Never commit secrets, tokens, the real `config/profile.yaml` (commit
  `config/profile.example.yaml`), the SQLite store, or any employer data. Never mention the
  author's employer, day job or a target employer in any file, commit message or doc.
- The HTTP user agent names the project only (`job-radar/<version>`), never a person or email.
- Tests never touch the network: parsers run on recorded fixtures.
- Never rename or drop a column in the same release as the code that stops using it
  (expand/contract), or an older release breaks on the newer database.
- No paid LLM APIs (decision 001): LLM extraction uses LM Studio's local endpoint.
- Never loosen a test or lower the coverage gate to make a change pass without saying why.

## Workflow
- `uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run pytest`
  before every commit (run each as its own command if you need the exit code).
- Commit small logical changes directly to `main` and push; stage explicit paths. Confirm CI
  is green after each push. Commit messages end with the co-author line used in the owner's
  repos.
- Releases are tags (`v0.1`, `v0.2`, `v0.3`); see `docs/RUNBOOK.md` for rollback.
