"""Command line: ``jobradar <command>``."""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from collections import Counter
from collections.abc import Iterator, Sequence
from pathlib import Path

from jobradar import __version__, logs
from jobradar.config import SourcesConfig, load_sources_config
from jobradar.extract.schema import RawJob
from jobradar.extract.taxonomy import load_taxonomy
from jobradar.filters import Status
from jobradar.http import PoliteClient, SqliteHttpCache
from jobradar.pipeline import (
    build_report_data,
    classify_stored,
    extract_pending,
    fetch_all,
    run_source,
)
from jobradar.profile import load_profile
from jobradar.report import render
from jobradar.settings import Settings
from jobradar.sources import build_tasks
from jobradar.store import connect, last_runs


def make_client(cfg: SourcesConfig, conn: sqlite3.Connection) -> PoliteClient:
    """The one place a real HTTP client is built (tests replace this function)."""
    return PoliteClient(
        min_interval=cfg.http.min_interval_seconds,
        timeout=cfg.http.timeout_seconds,
        max_retries=cfg.http.max_retries,
        cache=SqliteHttpCache(conn),
    )


def _read_jsonl(path: Path, source: str) -> Iterator[RawJob]:
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                record = json.loads(line)
                if record.get("source", source) != source:
                    raise ValueError(f"{path}: record from {record['source']!r}, not {source!r}")
                yield RawJob.model_validate({**record, "source": source})


def _cmd_init(conn: sqlite3.Connection, _args: argparse.Namespace) -> int:
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    print(f"store ready, schema version {version}")
    return 0


def _cmd_ingest_file(conn: sqlite3.Connection, args: argparse.Namespace) -> int:
    result = run_source(conn, args.source, lambda: _read_jsonl(args.path, args.source))
    if result.stats is None:
        print(f"{args.source}: failed: {result.error}", file=sys.stderr)
        return 1
    s = result.stats
    print(
        f"{args.source}: {s.fetched} read, {s.inserted} new, {s.updated} updated, "
        f"{s.unchanged} unchanged, {s.stale} stale"
    )
    return 0


def _cmd_fetch(conn: sqlite3.Connection, args: argparse.Namespace) -> int:
    cfg = load_sources_config(args.settings.config_dir / "sources.yaml")
    tasks = build_tasks(cfg)
    if args.only:
        tasks = [t for t in tasks if any(t.label.startswith(p) for p in args.only)]
    if not tasks:
        print("no enabled source matches", file=sys.stderr)
        return 2
    with make_client(cfg, conn) as client:
        results = fetch_all(conn, tasks, client)
    for r in results:
        if r.stats is None:
            print(f"{r.source:<28} FAILED  {r.error}")
        else:
            s = r.stats
            print(
                f"{r.source:<28} {s.fetched:>4} fetched {s.inserted:>4} new "
                f"{s.updated:>3} updated {s.stale:>3} stale"
            )
    failed = sum(not r.ok for r in results)
    print(f"{len(results) - failed}/{len(results)} sources ok")
    return 1 if failed else 0


def _cmd_filter(conn: sqlite3.Connection, args: argparse.Namespace) -> int:
    cfg = load_sources_config(args.settings.config_dir / "sources.yaml")
    profile, _ = load_profile(args.settings.config_dir)
    accept = profile.eligibility.accept
    jobs = classify_stored(conn, cfg.target_roles)
    remote = [j for j in jobs if j.flags.remote]
    target = [j for j in remote if j.flags.target]
    print(f"{len(jobs)} distinct ads, {len(remote)} remote, {len(target)} target roles")
    for status in Status:
        scopes = Counter(
            j.flags.eligibility.scope for j in remote if j.flags.eligibility.status is status
        )
        detail = ", ".join(f"{scope} {n}" for scope, n in scopes.most_common())
        print(f"  {status.value:<10} {sum(scopes.values()):>5}  {detail}")
    wanted = [j for j in target if j.wanted(accept)]
    print(f"\n{len(wanted)} target roles open to you ({', '.join(accept)}):")
    for j in wanted[: args.limit]:
        r = j.row
        print(
            f"  {r['title'][:60]:<60} {r['company'][:24]:<24} {j.flags.eligibility.scope:<9} "
            f"{r['source']:<14} {r['url']}"
        )
    return 0


def _cmd_extract(conn: sqlite3.Connection, args: argparse.Namespace) -> int:
    taxonomy = load_taxonomy(args.settings.config_dir / "taxonomy.yaml")
    stats = extract_pending(conn, taxonomy)
    print(f"{stats.extracted} ads extracted, {stats.conflicts} skipped (changed meanwhile)")
    return 0


def _cmd_report(conn: sqlite3.Connection, args: argparse.Namespace) -> int:
    config_dir = args.settings.config_dir
    cfg = load_sources_config(config_dir / "sources.yaml")
    taxonomy = load_taxonomy(config_dir / "taxonomy.yaml")
    profile, profile_path = load_profile(config_dir)
    extract_pending(conn, taxonomy)  # never report on stale extractions
    data = build_report_data(conn, cfg.target_roles, profile, profile_path.name)
    out = args.out or Path("reports") / f"{data.day.isoformat()}.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render(data, taxonomy), encoding="utf-8")
    print(
        f"{out}: {len(data.wanted)} open target roles, top gap: "
        f"{taxonomy.name(data.missing[0].skill_id) if data.missing else 'none'}"
    )
    return 0


def _cmd_status(conn: sqlite3.Connection, _args: argparse.Namespace) -> int:
    jobs = conn.execute("SELECT count(*) AS n, count(duplicate_of) AS dups FROM jobs").fetchone()
    print(f"jobs: {jobs['n']} ({jobs['dups']} cross-source duplicates)")
    for r in last_runs(conn):
        detail = r["error"] or f"{r['fetched']} fetched, {r['inserted']} new"
        print(f"{r['source']:<16} {r['status']:<8} {r['started_at']}  {detail}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="jobradar", description=__doc__)
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("init", help="create or migrate the store").set_defaults(func=_cmd_init)
    ingest = sub.add_parser("ingest-file", help="store jobs from a JSONL file of RawJob records")
    ingest.add_argument("path", type=Path)
    ingest.add_argument("--source", required=True)
    ingest.set_defaults(func=_cmd_ingest_file)
    fetch = sub.add_parser("fetch", help="fetch every enabled source in config/sources.yaml")
    fetch.add_argument(
        "--only", nargs="+", metavar="LABEL", help="only tasks whose label starts with these"
    )
    fetch.set_defaults(func=_cmd_fetch)
    sub.add_parser(
        "extract", help="rule-based extraction for ads without a current extraction"
    ).set_defaults(func=_cmd_extract)
    report = sub.add_parser("report", help="write the weekly gap report (Markdown)")
    report.add_argument("--out", type=Path, help="output file (default reports/<date>.md)")
    report.set_defaults(func=_cmd_report)
    filt = sub.add_parser("filter", help="remote / eligibility / target-role counts and matches")
    filt.add_argument("--limit", type=int, default=50, help="matches to list (default 50)")
    filt.set_defaults(func=_cmd_filter)
    sub.add_parser("status", help="job counts and the last run per source").set_defaults(
        func=_cmd_status
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    settings = Settings.from_env()
    args.settings = settings
    logs.setup(settings.log_level)
    conn = connect(settings.db_path)
    try:
        code: int = args.func(conn, args)
    finally:
        conn.close()
    return code


if __name__ == "__main__":
    raise SystemExit(main())
