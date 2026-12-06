# Runbook

Job Radar is a local command-line tool that runs once a week on the owner's machine. There is
no server to deploy, so "production" is the weekly run against `data/jobradar.sqlite3`.

## How to tell something is broken
- `uv run jobradar status` prints the last run per source. Any `failed` row carries the error
  (HTTP status, parse error). A source whose `fetched` count drops to 0 while its status is
  `ok` usually means its API changed shape.
- Logs are JSON lines on stderr; each carries `version`, `run_id` and `source`.
- The weekly report (Phase 4) states the share of ads per source, so a silent drop shows.

## Turning a broken source off (fastest fix, no code change)
Set `enabled: false` for it in `config/sources.yaml` (Phase 1). The other sources keep
running; a failing source never stops them anyway.

## Rolling back a release
1. Back up the store first: `cp data/jobradar.sqlite3 data/jobradar.$(date +%F).sqlite3`.
2. Check out the previous tag (`git checkout v0.1`) and `uv sync`.
3. Migrations are expand-only, so an older release still reads a newer database: the extra
   tables and columns are ignored. If a release ever ships a contract step (dropping or
   renaming), it says so in its notes and the backup from step 1 is the rollback.
4. To undo a change permanently: `git revert <sha>` on `main`, push, wait for CI.

## Testing a change on real data without touching the real store
Point the run at a copy: `JOBRADAR_DB=data/staging.sqlite3 uv run jobradar ...`. That is the
project's staging: same code, same config, separate data.
