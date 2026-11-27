#!/usr/bin/env python3
"""Build $C9_DATA_DIR/c9.duckdb: one view per processed parquet (absolute paths), v_row_counts, v_grid_games_clean.

Regenerated from scratch on every run. --without-grid leaves out every GRID parquet and v_grid_games_clean.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from c9data import paths
from c9data.core.duck import build_duckdb


def main(argv: list[str] | None = None, *, repo_root: Path | None = None, env: dict[str, str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--without-grid", action="store_true", help="no grid_* view and no v_grid_games_clean")
    args = ap.parse_args(argv)
    try:
        p = paths.resolve_paths(env, repo_root)
    except paths.PathsError as e:
        print(f"FAIL paths: {e}")
        return 2
    try:
        build_duckdb(p.c9_data_dir, with_grid=not args.without_grid, out=print)
    except RuntimeError as e:
        print(f"FAIL duckdb: {e}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
