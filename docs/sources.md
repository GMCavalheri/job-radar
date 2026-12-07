# Sources: access, terms, attribution and rate limits

Checked on **2026-12-06** by reading each source's API documentation, terms of service and
`robots.txt`. Re-check once a year, and whenever a source starts failing: an API that changes
shape often comes with changed terms.

Job Radar is a personal research tool. It reads public job ads once a week, stores them in a
local SQLite file that is never committed, and produces reports for its owner. It never
republishes ads in bulk, never submits them to other job boards, aggregators, Google Jobs or
LinkedIn, and never collects personal data about recruiters or candidates. Every job a report
mentions links back to the ad on the source that published it and names that source.

The HTTP user agent is `job-radar/<version>`: it names the project only.

## Summary

| Source | Access | Allowed? | Rate used by Job Radar | Attribution |
|---|---|---|---|---|
| Remotive | Public JSON API | Yes, by its API terms | 1 request for the full list, weekly (terms: ≤ 4 per day, never > 2 per minute) | Link to the Remotive URL and name Remotive |
| Remote OK | Public JSON API | Yes, by its API terms | 1 request, weekly | Followed link to the Remote OK URL, name "Remote OK", no logo |
| Himalayas | Public JSON API (no key) | Yes, terms clause 30A | ≤ 20 requests per query, 2 s apart, weekly | Visible link to the job on Himalayas; Apply links unchanged |
| We Work Remotely | Public RSS feeds | Yes: public feeds, `robots.txt` allows them, terms do not forbid it | 1 request per feed, weekly, conditional GET | Link to the WWR URL |
| Arbeitnow | Public JSON API | Yes, "free public API, please do not abuse" | ≤ 3 pages, weekly | Link back (requested) |
| Greenhouse boards | Public Job Board API | Yes: unauthenticated GET endpoints made for career pages | 1 request per company, weekly | Link to the posting |
| Lever boards | Public Postings API | Yes, same | 1 request per company, weekly | Link to the posting |
| Ashby boards | Public Job Posting API | Yes, same | 1 request per company, weekly | Link to the posting |

All sources are fetched at most once per weekly run, with at least 2 s between requests to the
same host, retries with exponential backoff on 429 and 5xx, and `Retry-After` honoured.

## Not allowed

- **LinkedIn, Indeed, Glassdoor**: their terms forbid automated access; no scraping, no
  unofficial APIs, no browser automation.
- **Any page behind a login**, and any site whose terms forbid automated access.
- **Personal data** about recruiters, hiring managers or other candidates: names, emails and
  phone numbers inside ad text are not extracted into structured fields and never reported.
- **Bulk republication** of ads from any source (Himalayas, Remotive and Remote OK forbid it
  explicitly). Reports quote at most a title, company, source and link per job.

## Per source

### Remotive
- Endpoint: `GET https://remotive.com/api/remote-jobs` (the full list in one request; the
  `category` parameter would cost one request per category, and the terms ask for at most
  about 4 a day, so the target-role filter narrows the list locally).
- Terms (API documentation and the `0-legal-notice` field in every response): access is
  granted so developers can share Remotive's jobs further; link back to the Remotive URL **and**
  mention Remotive as the source; do not submit the jobs to third-party sites (Jooble, Neuvoo,
  Google Jobs, LinkedIn Jobs); do not use them to collect sign-ups; at most about 4 requests a
  day, more than 2 per minute are blocked. Jobs are delayed by 24 hours.
- `robots.txt` disallows `/api/*` for crawlers. Job Radar is not a crawler: it calls the
  documented API that Remotive publishes for developers, within the documented limits. If
  Remotive ever states that the API is closed to automated clients, disable the source.

### Remote OK
- Endpoint: `GET https://remoteok.com/api` (the first array element is the legal notice).
- Terms (the `legal` field and `/legal`): link back with a followed link to the job's URL on
  Remote OK and mention Remote OK as the source, or API access is suspended. The name may be
  used; the logo may not.
- `robots.txt` allows all paths and sets `Content-Signal: search=yes, ai-train=no`. Job Radar
  never trains models. Until Phase 6 settles it, Remote OK ads are **excluded from the local
  LLM extractor** and from the labelled evaluation set; the rule-based extractor handles them.

### Himalayas
- Endpoints: `GET https://himalayas.app/jobs/api/search?q=<query>&country=Brazil&page=<n>`
  (a country filter includes worldwide roles open to that country) and the cursor-paginated
  browse feed `GET /jobs/api`. Max 20 jobs per page; no key needed (lower limits without one).
- Terms: clause 30 forbids scraping the site, and clause 30A exempts "use of our public API,
  job feeds and MCP server in line with their published documentation and rate limits". API
  terms: use `applicationLink` unchanged for Apply, show a visible link to the job on
  Himalayas, show jobs only on sites you operate, never pass them on to other boards or
  aggregators, remove jobs once they expire.
- Useful fields: `locationRestrictions` and `timezoneRestrictions` (structured eligibility),
  `minSalary`, `maxSalary`, `currency`, `seniority`.

### We Work Remotely
- Endpoints: category RSS feeds `https://weworkremotely.com/categories/<slug>.rss`. We use
  `remote-back-end-programming-jobs`, `remote-full-stack-programming-jobs`,
  `remote-devops-sysadmin-jobs`, `all-other-remote-jobs`. Items carry `<region>`,
  `<country>` and `<skills>`.
- Terms (Terms and Conditions, updated 2026-10-23): nothing on automated access or feeds.
  `robots.txt` allows everything except account and admin paths. The feeds declare
  `ttl 60` and send an `ETag`, so requests are conditional (`If-None-Match`).
- The terms page blocks non-browser clients (HTTP 403); it was read in a browser.

### Arbeitnow
- Endpoint: `GET https://www.arbeitnow.com/api/job-board-api?page=<n>` (300 jobs per page,
  ordered by `created_at`, updated hourly; field `remote` is a boolean). Mostly Germany and
  Europe: useful for EUR roles.
- Terms (`meta.terms` field and the API blog post): free public API, "please do not abuse",
  linking back appreciated, commercial use needs a paid arrangement (Job Radar is not
  commercial). Site terms section 11 provides the API "as is".

### Greenhouse, Lever and Ashby (company watch-list)
- `GET https://boards-api.greenhouse.io/v1/boards/<token>/jobs?content=true`
- `GET https://api.lever.co/v0/postings/<company>?mode=json`
- `GET https://api.ashbyhq.com/posting-api/job-board/<org>?includeCompensation=true`
- These are the public, unauthenticated read endpoints the ATS vendors document for companies
  to publish their own career pages; only application submission needs a key, and Job Radar
  never submits applications. Greenhouse notes requests "may be rate limited"; one request
  per company per week is far below any limit.
- The watch-list lives in `config/sources.yaml`. Each token was checked on 2026-12-06 to
  belong to the intended company (several plausible tokens belonged to unrelated companies).

## Adding a source
1. Read its API documentation, terms of service and `robots.txt`; add a section here with
   the date checked, endpoint, terms, rate limit and attribution rule.
2. If the terms forbid automated access, or access needs a login, do not add it.
3. Add the module, a recorded fixture and a parser test (see `CLAUDE.md`).
