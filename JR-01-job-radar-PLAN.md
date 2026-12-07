# PLAN.md — JR-01: Job Radar (remote job ads → skill gaps)

> **Track:** 08 remote readiness (decision 009, 2026-12-06). **Status:** planned; to be built in its own chat and its own repository (`GMCavalheri/job-radar`, public from day one).
> **Budget:** supporting tool under remote-tech-foundations, pulled by need (decision 009). It is also a portfolio piece: a real data pipeline with a measured extraction step.
> **Paste this whole file into the new chat as the brief.**

## Overview
Job Radar collects remote job advertisements every week from sources that allow automated access, keeps the ones a Brazil-based (later Latin America-based) candidate can apply to, extracts what each ad requires, compares that with the owner's evidence of skills, and reports the gaps: per job, and ranked across all jobs.

## Objective
Answer three questions with data instead of guesses, every week:
1. **What do the target jobs actually ask for?** (skills, years, degree, English level, time zone, seniority, salary)
2. **What am I missing?** (per job and in total, weighted by how often a skill appears and how well the jobs that ask for it pay)
3. **Which jobs can I apply to from Brazil?** (eligibility: "anywhere", "LATAM", "Americas", "Brazil", or restricted to US/EU)

## Why This Project
- Decision 009 sets the target: a remote USD/EUR role as a reliability / predictive-maintenance (PHM) data scientist or data engineer by 2029–2031, with backups in energy, mining, rail and security data engineering. Point 2 of that decision is "measure the market with real job ads".
- Doing this by hand for 20–30 ads is possible once; doing it weekly for two years is not. A pipeline makes the trend visible (which skills are rising, which eligibility rules are common).
- The tool itself shows exactly what data-engineer ads ask for: ingestion from several APIs, normalisation, deduplication, a database, an NLP extraction step with an evaluation set, scheduled runs, tests and CI.

## Knowledge Covered
- [ ] REST APIs, RSS/Atom parsing, pagination, rate limiting, retries with backoff, caching (ETag/If-Modified-Since where supported)
- [ ] Respecting terms of service and robots.txt; attribution requirements; storing only public data
- [ ] Data modelling for a small analytical store (SQLite or DuckDB), idempotent loads, deduplication by content hash
- [ ] Text normalisation (HTML to text, language detection, boilerplate removal)
- [ ] Rule-based information extraction (taxonomy matching, regular expressions, negation and "nice to have" handling)
- [ ] Skills taxonomies (ESCO, O*NET) and building a small custom taxonomy with synonyms
- [ ] LLM-based extraction with a local model (LM Studio, already installed), structured JSON output, schema validation
- [ ] Evaluation: a hand-labelled set, precision/recall/F1 per field, error analysis; rules vs LLM comparison
- [ ] Gap scoring and ranking; simple time-series trends
- [ ] Scheduling (systemd timer or cron locally; GitHub Actions optional), logging, observability basics
- [ ] Reporting: Markdown reports, then a Streamlit dashboard
- [ ] Packaging and quality: `uv`, `ruff`, `pytest`, CI, typed config

## Prerequisites / Background
- Python, SQL, basic HTTP. Everything else is learned in the phases.
- LM Studio with a small instruction model (Gemma or Qwen class) running on the RTX 2060 (6 GB) for v0.2.

## Data / Dataset
**Sources (verify each one's current terms in Phase 0, and record them in `docs/sources.md`):**
| Source | Access | Notes |
|---|---|---|
| Remotive | Public JSON API (`remotive.com/api/remote-jobs`, category/search parameters) | Attribution and link back required; do not poll aggressively (data can be delayed) |
| Remote OK | Public JSON API (`remoteok.com/api`) | Terms require linking back and naming Remote OK as the source |
| Himalayas | Public jobs API | Check rate limits and attribution |
| We Work Remotely | RSS feeds per category | Parse RSS; respect caching headers |
| Arbeitnow | Public job-board API | Mostly Europe; useful for EUR roles |
| Greenhouse boards | `boards-api.greenhouse.io/v1/boards/{token}/jobs?content=true` | For a **watch-list** of companies (lessors, aviation software, APM/PHM vendors, energy analytics) |
| Lever boards | `api.lever.co/v0/postings/{company}?mode=json` | Same watch-list approach |
| Ashby boards | `api.ashbyhq.com/posting-api/job-board/{org}` | Same; some include compensation |

**Not allowed:** scraping LinkedIn, Indeed, Glassdoor or any site whose terms forbid automated access. No login-protected pages. No personal data about recruiters or other candidates.

**Skills taxonomy:** start from the free ESCO skills list (European Commission) and O*NET technology skills, filtered to the target domains, plus a hand-written `taxonomy.yaml` with synonyms (e.g., `weibull` ← "Weibull analysis", "life data analysis"; `pyspark` ← "Spark", "PySpark").

**Owner profile:** `profile.yaml`, written by the owner, listing skills with a level and **evidence links** (public repo URLs, papers, certificates). Example:
```yaml
skills:
  - id: weibull
    level: strong
    evidence: ["https://github.com/GMCavalheri/bayesian-small-fleet-reliability"]
  - id: airflow
    level: none
eligibility:
  base_country: BR
  accept: [anywhere, latam, americas, brazil]
english: B2   # update after each retest
```
Never put employer data in the profile or anywhere in the repo.

## Tech Stack
- Python 3.12+, `uv`, `httpx`, `feedparser`, `selectolax` or `beautifulsoup4` (HTML to text), `pydantic` (schemas and config)
- SQLite (v0.1) or DuckDB (if analytics grow); SQL migrations kept simple
- `rapidfuzz` for fuzzy synonym matching; `langdetect` or similar
- LM Studio's local OpenAI-compatible endpoint for v0.2 (no paid API: decision 001)
- Streamlit for v0.3; Matplotlib/Plotly for charts
- `ruff`, `pytest`, GitHub Actions (tests only; scheduled fetching runs locally unless the owner decides otherwise)

## Repository Structure
```
job-radar/
  src/jobradar/
    sources/          # one module per source: fetch() -> list[RawJob]
    normalize.py      # HTML->text, language, dedupe hash
    filters.py        # remote, eligibility, target keywords
    extract/
      rules.py        # taxonomy + regex extraction
      llm.py          # v0.2: local LLM JSON extraction
      schema.py       # pydantic models: Requirement, JobRecord
    match.py          # profile vs requirements -> gaps
    score.py          # gap ranking
    report.py         # weekly Markdown report, interview packs
    store.py          # SQLite/DuckDB access
    cli.py            # jobradar fetch | extract | report | eval
  config/
    sources.yaml      # enabled sources, queries, watch-list companies
    taxonomy.yaml     # skills, synonyms, categories
    profile.example.yaml
  eval/
    labelled_ads.jsonl  # 50 hand-labelled ads (public text only)
  reports/            # generated weekly reports (git-ignored or committed, owner's choice)
  docs/
    sources.md        # terms of use, attribution, rate limits per source
    design.md
  tests/
```

## Execution Plan
- [x] **Phase 0 — Sources and terms:** check each source's current API and terms; write `docs/sources.md`; decide the target-role keyword list and the company watch-list (start with 15–30 companies).
- [x] **Phase 1 — Ingestion (v0.1):** 3–4 sources, a common `RawJob` model, polite fetching (rate limit, retries, user agent naming the project without personal details), SQLite store, dedupe by normalised title + company + content hash. Tests with recorded fixtures (no network in tests).
- [x] **Phase 2 — Filters:** remote-only, eligibility parser (anywhere / LATAM / Americas / Brazil vs US-only, EU-only, "must reside in"), target-role filter. Unit tests with tricky real phrasings.
- [x] **Phase 3 — Rule-based extraction:** taxonomy matching with synonyms; regex for years of experience, degree, English level, salary ranges and currency, time-zone overlap, seniority; split "required" vs "nice to have"; handle negations.
- [x] **Phase 4 — Matching and gap report:** compare with `profile.yaml`; per-job gap card (have / partial / missing, with evidence links); weekly Markdown report: top 20 missing skills weighted by frequency × pay × eligibility; share of ads open to Brazil; new ads this week. **v0.1 done here.**
- [ ] **Phase 5 — Evaluation set:** hand-label 50 ads (fields: skills required, skills nice-to-have, years, English, eligibility, salary). Measure the rule-based extractor: precision, recall, F1 per field. Write the error analysis.
- [ ] **Phase 6 — Local LLM extraction (v0.2):** prompt a local model to return JSON matching the pydantic schema; validate; retry on invalid JSON; compare with rules on the same 50 ads; keep the better extractor per field or a hybrid. Record speed per ad on the RTX 2060.
- [ ] **Phase 7 — Dashboard and trends (v0.3):** Streamlit: filters, gap ranking, skill trends over weeks, eligibility trends; export an **interview pack** JSON per selected job for the English teacher app (see ELT-01).
- [ ] **Phase 8 — Scheduling and publishing:** weekly local timer; README written as a job application (problem, numbers, skills shown, architecture diagram, limits); blog post EN + PT; 2-minute English video; optional JOSS-style paper later.

## Validation Strategy
- Every source parser tested against saved fixtures; ingestion is idempotent (running twice adds nothing).
- Eligibility parser tested on a curated list of real phrasings, including tricky ones ("Remote (US only)", "Remote — LATAM time zones", "must be authorised to work in the EU").
- Extraction measured on the labelled set; numbers reported in the README, not just claimed.
- Gap report sanity checks: a skill listed as "strong" in the profile can never appear as missing; changing the profile changes the report in the expected direction.

## Deliverables
- Public repo `job-radar` (v0.1, v0.2, v0.3 tags), README as a job application, `docs/sources.md` with terms and attribution.
- Weekly gap reports (private or public, owner's choice).
- An evaluation table: rules vs local LLM, per field.
- Interview-pack export used by the English teacher app.

## Portfolio Differentiators
- An honest evaluation of a local LLM against a rule-based baseline on a labelled set, with cost zero.
- A tool that is used every week by its author to steer a real career plan: a story recruiters remember.
- Domain-specific taxonomy for reliability, PHM and asset-management jobs, which generic job tools do not have.

## Possible Extensions
- Salary normalisation to USD per year with exchange rates; seniority-adjusted pay bands.
- Alerts (email or phone notification) when a high-match, eligible job appears.
- Company research cards (public information only): size, product, remote policy, time zones.
- Spanish and Portuguese ads for the Latin American market.
- Contribute the taxonomy as a small open dataset (Zenodo DOI).

## Rules for the new repository (copy into its CLAUDE.md)
- Public data only; respect every source's terms, rate limits and attribution; no scraping of sites that forbid it.
- Never commit secrets, tokens, the real `profile.yaml` if the owner wants it private (commit `profile.example.yaml`), or any employer data.
- `uv run ruff check . && uv run ruff format --check . && uv run pytest` before every commit.
- Files in English. Commit messages end with the co-author line used in the owner's repos.
