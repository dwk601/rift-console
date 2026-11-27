#!/usr/bin/env python3
"""Build the core_* crosswalk tables under $C9_DATA_DIR/processed/core from the processed source tables.

Reads only processed/<source>/*.parquet (nothing is fetched). Flags:
  --without-grid          build without GRID (no grid_* column or table; for the post-hackathon purge)
  --no-player-crosswalk   skip core_game_participants (in-game handles and source ids of one player)
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from c9data import paths
from c9data.core.build import CoreBuildError, build_core


def main(argv: list[str] | None = None, *, repo_root: Path | None = None, env: dict[str, str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--without-grid", action="store_true", help="do not read GRID; write no grid_* column")
    ap.add_argument("--no-player-crosswalk", action="store_true", help="skip core_game_participants")
    args = ap.parse_args(argv)
    try:
        p = paths.resolve_paths(env, repo_root)
    except paths.PathsError as e:
        print(f"FAIL paths: {e}")
        return 2
    try:
        res = build_core(
            p.processed_root,
            with_grid=not args.without_grid,
            player_crosswalk=not args.no_player_crosswalk,
            out=print,
        )
    except CoreBuildError as e:
        print(f"FAIL core: {e}")
        return 1
    print("stats: " + ", ".join(f"{k}={v}" for k, v in sorted(res.stats.items())))
    return 0


if __name__ == "__main__":
    sys.exit(main())
