#!/usr/bin/env python3
"""Sparse-clone the GRID starter (if absent), then normalise every LCK feed to processed/grid/*.parquet.

Writes only $STL_DATA_DIR (clone) and $C9_DATA_DIR/processed/grid/. --offline never touches the network:
it needs the clone with every LCK feed already checked out.
"""

from __future__ import annotations

import argparse
import datetime as dt
import sys
import time

from c9data import paths
from c9data.sources.grid import clone, normalize

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--offline", action="store_true", help="no network: use the existing clone only")
    args = ap.parse_args(argv)
    try:
        p = paths.resolve_paths()
    except paths.PathsError as e:
        print(f"FAIL paths: {e}")
        return 2
    t0 = time.perf_counter()
    try:
        sha = clone.ensure_clone(p.stl_data_dir, offline=args.offline)
        out_dir = p.processed("grid")
        ex = normalize.normalize(p.stl_data_dir, out_dir)
    except (clone.CloneError, normalize.FeedError) as e:
        print(f"FAIL grid: {e}")
        return 1
    counts = {k: len(v) for k, v in ex.rows.items()}
    normalize.write_source_json(
        out_dir,
        {
            "source": "grid",
            "grid_head": sha,
            "grid_head_short": sha[:7],
            "fetched_at": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
            "normalize_seconds": round(ex.seconds, 2),
            "offline": args.offline,
            "counts": counts,
            "notes": {k: v for k, v in sorted(ex.counts.items())},
        },
    )
    print(f"grid: HEAD {sha[:7]}; series {ex.n_series}; rows {counts}")
    print(f"grid: normalize {ex.seconds:.1f}s, total {time.perf_counter() - t0:.1f}s; wrote {out_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
