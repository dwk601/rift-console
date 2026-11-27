#!/usr/bin/env python3
"""Validate the repository and the data pipeline outputs.

Every invocation runs the git guard. Modes (exactly one): --git-only, --source NAME, --all.
Writes nothing, except --all --write-manifest (processed/manifest.json under C9_DATA_DIR).
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sys
import uuid
from collections.abc import Callable
from pathlib import Path

from c9data import gitguard, paths
from c9data.registry import Context, Registry, default_registry
from c9data.validation import SourceReport

GRID_RE = re.compile(r"(^|_)grid(_|$)", re.IGNORECASE)


def assert_no_grid(c9_dir: Path) -> list[str]:
    """Return problems: any grid_* table, view, column, parquet file or grid dir under the data root."""
    import duckdb
    import pyarrow.parquet as pq

    fails: list[str] = []
    processed = c9_dir / "processed"
    if (processed / "grid").exists():
        fails.append("processed/grid exists")
    for f in sorted(processed.rglob("*.parquet")) if processed.is_dir() else []:
        if GRID_RE.search(f.stem):
            fails.append(f"grid parquet file: {f.relative_to(c9_dir)}")
        for col in pq.read_schema(f).names:
            if GRID_RE.search(col):
                fails.append(f"grid column {col} in {f.relative_to(c9_dir)}")
    db = c9_dir / "c9.duckdb"
    if db.is_file():
        con = duckdb.connect(str(db), read_only=True)
        try:
            for t, c in con.execute("select table_name, column_name from information_schema.columns").fetchall():
                if GRID_RE.search(t):
                    fails.append(f"duckdb table/view {t}")
                elif GRID_RE.search(c):
                    fails.append(f"duckdb column {t}.{c}")
            for (t,) in con.execute("select table_name from information_schema.tables").fetchall():
                if GRID_RE.search(t):
                    fails.append(f"duckdb table/view {t}")
        finally:
            con.close()
    return sorted(set(fails))


def write_manifest(path: Path, reports: list[SourceReport], now: dt.datetime) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    doc = {
        "generated_at": now.astimezone(dt.UTC).isoformat(timespec="seconds"),
        "sources": {r.source: r.to_manifest() for r in reports},
    }
    tmp = path.parent / f".{path.name}.{uuid.uuid4().hex}.tmp"
    try:
        tmp.write_text(json.dumps(doc, indent=2, sort_keys=True) + "\n")
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def main(
    argv: list[str] | None = None,
    *,
    registry: Registry | None = None,
    repo_root: Path | None = None,
    env: dict[str, str] | None = None,
    out: Callable[[str], None] = print,
    now: Callable[[], dt.datetime] = lambda: dt.datetime.now(dt.UTC),
) -> int:
    registry = registry or default_registry()
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--git-only", action="store_true", help="run only the git guard")
    mode.add_argument("--source", choices=registry.names, help="validate one source")
    mode.add_argument("--all", action="store_true", help="validate every local source")
    ap.add_argument("--write-manifest", action="store_true", help="with --all: write processed/manifest.json")
    ap.add_argument("--require-content-guard", action="store_true", help="fail when a content check is skipped")
    ap.add_argument("--without-grid", action="store_true", help="skip grid and assert no grid_* artefact exists")
    args = ap.parse_args(argv)
    if args.write_manifest and not args.all:
        ap.error("--write-manifest requires --all")
    if args.without_grid and args.source == "grid":
        ap.error("--without-grid conflicts with --source grid")

    try:
        p = paths.resolve_paths(env, repo_root)
    except paths.PathsError as e:
        out(f"FAIL paths: {e}")
        return 2

    failed = False

    def fail(msg: str) -> None:
        nonlocal failed
        failed = True
        out(f"FAIL {msg}")

    guard = gitguard.git_guard(p.repo_root, p.stl_data_dir)
    for n in guard.notes:
        out(n)
    for f in guard.failures:
        fail(f"git guard: {f}")
    skipped = guard.skipped
    if not guard.failures:
        out("PASS git guard")

    if args.without_grid:
        problems = assert_no_grid(p.c9_data_dir)
        for q in problems:
            fail(f"without-grid: {q}")
        if not problems:
            out("PASS without-grid: no grid_* table, view or column")

    reports: list[SourceReport] = []
    if args.source or args.all:
        names = [args.source] if args.source else [n for n in registry.names if not (args.without_grid and n == "grid")]
        for name in names:
            ctx = Context(p.c9_data_dir, p.stl_data_dir, name)
            try:
                rep = registry.validator(name)(ctx)
            except NotImplementedError as e:
                fail(f"{name}: not implemented ({e})")
                continue
            except Exception as e:  # a crashing validator is a failed validator
                fail(f"{name}: {type(e).__name__}: {e}")
                continue
            reports.append(rep)
            bad = [c for c in rep.checks if not c.ok]
            for c in bad:
                fail(f"{name}: {c.name}: {c.detail}")
            if not bad:
                out(f"PASS {name}: {len(rep.checks)} checks")

    if skipped and args.require_content_guard:
        fail("a content check was skipped and --require-content-guard is set")
    if args.write_manifest:
        if failed:
            out("manifest not written: run failed")
        else:
            write_manifest(p.manifest, reports, now())
            out(f"manifest written: {p.manifest}")
    out("RESULT FAIL" if failed else "RESULT OK")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
