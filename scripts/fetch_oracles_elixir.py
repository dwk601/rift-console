#!/usr/bin/env python3
"""Fetch Oracle's Elixir yearly CSVs (once) and normalize them to processed/oracles_elixir/*.parquet."""

from __future__ import annotations

import argparse
import sys

from c9data import paths
from c9data.sources.oracles_elixir import download, normalize, pipeline


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--refresh", action="store_true", help="re-download both CSVs even if present in raw/")
    ap.add_argument("--offline", action="store_true", help="never touch the network; normalize the raw files")
    args = ap.parse_args(argv)
    if args.refresh and args.offline:
        ap.error("--refresh conflicts with --offline")
    try:
        p = paths.resolve_paths()
        res = pipeline.run(p, refresh=args.refresh, offline=args.offline, contact=paths.setting("C9_HTTP_CONTACT"))
    except (paths.PathsError, download.DownloadError, normalize.NormalizeError) as e:
        print(f"FAIL {type(e).__name__}: {e}")
        return 1
    s = res.stats
    print(f"oracles_elixir: downloads={res.requests} raw_rows={s.raw_rows} dup_keys={s.duplicate_keys} "
          f"conflicts={s.duplicate_conflicts} lck_teams={s.lck_team_ids}")
    print("games_by_league=" + ",".join(f"{k}:{v}" for k, v in s.games_by_league.items()))
    print("tables " + " ".join(f"{k}={v}" for k, v in res.counts.items()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
