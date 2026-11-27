#!/usr/bin/env python3
"""Fetch Leaguepedia (Cargo API) into cache/leaguepedia and normalize to processed/leaguepedia.

Single process (lock file), >= 3 s between requests, disk cache. --offline replays the cache.
"""

from __future__ import annotations

import argparse
import sys

from c9data import paths
from c9data.sources.leaguepedia import cargo, fetch


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--offline", action="store_true", help="use the cache only; make no request")
    ap.add_argument("--refresh", action="store_true", help="clear cached pages first, then fetch again")
    args = ap.parse_args(argv)
    if args.offline and args.refresh:
        ap.error("--offline and --refresh are mutually exclusive")
    p = paths.resolve_paths()
    try:
        res = fetch.run(p, offline=args.offline, refresh=args.refresh)
    except cargo.LockHeld as e:
        print(f"FAIL {e}")
        return 2
    nz = res.normalized
    print(
        f"leaguepedia: requests={res.requests} cache_hits={res.cache_hits} cold_run_queries={res.queries}"
    )
    print(
        f"tournaments={len(nz.tournaments)} matches={len(nz.matches)} games={len(nz.games)} "
        f"players={len(nz.players)} draft={len(nz.draft)} orphan_pick_bans={len(nz.orphan_pick_bans)}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
