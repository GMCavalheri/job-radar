# Switches (the project's feature flags)

Job Radar is a single-user command-line tool, so it has no user allowlist or percentage
rollout. Its blast-radius controls are configuration switches that change behaviour without a
code change, each tested in both states.

| Switch | Where | Default | What it gates | Owner | Remove when |
|---|---|---|---|---|---|
| `sources.<name>.enabled` | `config/sources.yaml` | `true` | Whether a source is fetched at all: the kill switch for a source that breaks or changes its terms | owner | never (permanent) |
| `sources.arbeitnow.remote_only` | `config/sources.yaml` | `true` | Drop on-site Arbeitnow ads at fetch time | owner | never (permanent) |
| `watchlist.<ats>` entries | `config/sources.yaml` | — | Remove a company to stop reading its board | owner | never (permanent) |

Tests: `tests/unit/test_config.py::test_a_disabled_source_builds_no_task`,
`tests/unit/test_sources.py::test_arbeitnow_keeps_only_remote_jobs_when_asked`.

Planned: an `extractor: rules | llm | hybrid` switch (Phase 6), defaulting to `rules` until the
evaluation set shows the LLM is better on a field.
