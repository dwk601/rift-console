#!/usr/bin/env python3
"""Fetch the pinned gptilt/lol-esports-matches parquet files and normalize the scoped tables.

Writes only raw/gptilt/ and processed/gptilt/ under C9_DATA_DIR. Raw files are reused when they
match the revision (checksummed); --offline never touches the network.
"""

from __future__ import annotations

import argparse
import sys

from c9data import paths
from c9data.sources.gptilt.fetch import FetchError, run
from c9data.sources.gptilt.tables import DEFAULT_REVISION


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--revision", default=DEFAULT_REVISION, help="40-character HF commit sha (default: pinned)")
    ap.add_argument("--offline", action="store_true", help="use raw files only; make no requests")
    ap.add_argument("--force", action="store_true", help="re-download even when raw files are current")
    args = ap.parse_args(argv)
    try:
        p = paths.resolve_paths()
        run(
            p,
            revision=args.revision,
            offline=args.offline,
            force=args.force,
            contact=paths.setting("C9_HTTP_CONTACT"),
        )
    except (paths.PathsError, FetchError) as e:
        print(f"FAIL {e}")
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
