# Design

## Pipeline

```
sources/* ──fetch──▶ RawJob ──store.ingest──▶ jobs (SQLite)
                                                │
                     filters.classify ◀─────────┤  remote? eligible from Brazil? target role?
                                                │
             extract/rules.extract ◀────────────┘  skills (required / nice), years, degree,
                     │                             English, salary, time zones, seniority
                     ▼
               extractions ──▶ match (profile) ──▶ score ──▶ report      (Phase 4)
```

Every stage after the fetch is a pure function of what is stored, so it can be re-run at any
time. The store keeps the raw HTML and the flattened text of every version it has seen as
current, plus a log of every fetch.

## Identity, change and duplicates

- An ad is `(source, source_id)`. Re-fetching an unchanged ad only moves `last_seen`.
- `content_hash` covers title, company, text, location and salary. A change bumps `version`;
  an older snapshot arriving late (a slow concurrent run) is counted as `stale` and ignored.
- The same posting on two sources (same normalised title and company) is stored twice and
  linked through `duplicate_of`; reports count it once. On one source, two ads count as
  duplicates only if their text is identical too (one posting per city).

## Eligibility (Phase 2)

Read from the location field first, then residency phrases in the text. Brazil or Latin
America named in the location wins, even next to other regions. Otherwise a residency or
work-authorisation phrase ("must reside in the US") wins over a "Worldwide" badge. Then
"Americas", then "anywhere". A named region narrows "worldwide". Remote-only boards are
remote by definition; on ATS boards a Hybrid or on-site token wins over a Remote flag.

## Rule-based extraction (Phase 3)

The flattened text has one paragraph or bullet per line, and HTML headings end with ":". Each
line is read in the mode of the heading above it:

| Mode | Set by | Skills |
|---|---|---|
| intro | text before the first heading | required, except domain skills (industries named in the company pitch) |
| required | requirement, qualification, responsibility headings; any other `Heading:` | required |
| nice | "nice to have", "bonus", "preferred", "a plus" (heading or the line itself) | nice to have |
| ignore | benefits, perks, about us, equal opportunity | none |

A line with a negation ("no prior Tableau experience required") gives no skills. Paragraphs
of 80+ characters that a company repeats word for word in 3+ ads are boilerplate and skipped.

Skills come from `config/taxonomy.yaml`: whole-word matches of folded synonyms, plus a few
case-sensitive patterns for names that are also ordinary words (R, Go, Excel). Years,
degree, English level, salary, time zones and seniority are regular expressions (see
`extract/rules.py` and its tests for the accepted phrasings).

Each stored extraction records the job version and the extractor version (`RULES_VERSION`
plus a fingerprint of the taxonomy). A change to the ad, the rules or the taxonomy makes it
pending again. Saving an extraction for a job that changed meanwhile raises
`VersionConflict` and nothing stale is stored.

### Known limits (to be measured in Phase 5)

- Company pitches inside sections still leak domain skills when they are not repeated
  across ads (a company with one or two ads).
- Synonyms are exact; misspellings ("Pyhton") and paraphrases ("experience moving data
  between systems" for ETL) are missed. `rapidfuzz` fuzzy matching is a planned extension.
- English level is reported only when the ad states one; most US-targeted ads do not.
- The taxonomy is hand-written (83 skills). ESCO and O*NET are the planned sources for
  broadening it beyond the target domains.
- English and Portuguese phrasing is covered; Spanish is not yet.

## Matching and the report (Phase 4)

Each job gets a gap card: every skill it asks for is *have* (strong in the profile),
*partial* or *missing*. Required skills weigh 1 and nice-to-have 0.5; strong earns the full
weight, partial half. The match is earned ÷ asked weight.

Best-matching roles are ranked by earned ÷ (asked weight + 2), then by USD salary. The
prior of 2 keeps an ad that names one or two skills (often a short contract-gig ad) from
outranking one that names ten: 2 of 2 ranks at 0.5, 8 of 10 at 0.67. The report still prints
the plain match and the number of skills.

Skills to build are ranked across all open ads by demand × pay factor (see `score.py`).
