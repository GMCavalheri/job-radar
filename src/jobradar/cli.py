"""Command line: ``jobradar <command>``."""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from collections.abc import Iterator, Sequence
from pathlib import Path

from jobradar import __version__, logs
from jobradar.extract.schema import RawJob
from jobradar.pipeline import run_source
from jobradar.settings import Settings
from jobradar.store import connect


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


def _cmd_status(conn: sqlite3.Connection, _args: argparse.Namespace) -> int:
    jobs = conn.execute("SELECT count(*) AS n, count(duplicate_of) AS dups FROM jobs").fetchone()
    print(f"jobs: {jobs['n']} ({jobs['dups']} cross-source duplicates)")
    rows = conn.execute(
        """SELECT r.* FROM runs r
           JOIN (SELECT source, max(id) AS id FROM runs GROUP BY source) last USING (id)
           ORDER BY r.source"""
    ).fetchall()
    for r in rows:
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
    sub.add_parser("status", help="job counts and the last run per source").set_defaults(
        func=_cmd_status
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    settings = Settings.from_env()
    logs.setup(settings.log_level)
    conn = connect(settings.db_path)
    try:
        code: int = args.func(conn, args)
    finally:
        conn.close()
    return code


if __name__ == "__main__":
    raise SystemExit(main())
