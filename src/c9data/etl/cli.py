"""Load the existing local dataset into the dedicated PostgreSQL target."""

from __future__ import annotations

import argparse
import sys
from contextlib import closing

import psycopg

from c9data.dbconn import quiet_driver
from c9data.etl.loader import ReloadError, reload_dataset
from c9data.etl.target import TargetError, connect_target
from c9data.paths import PathsError, resolve_paths


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        self.exit(2, "c9-etl: invalid arguments; see --help.\n")


@quiet_driver()
def main(argv: list[str] | None = None) -> int:
    parser = _Parser(prog="c9-etl", description=__doc__)
    parser.add_argument("--without-grid", action="store_true", help="require an existing no-GRID build")
    args = parser.parse_args(argv)
    try:
        data_dir = resolve_paths().c9_data_dir
    except (PathsError, OSError, ValueError, RuntimeError):
        print("FAIL ETL: could not resolve the local dataset root.", file=sys.stderr)
        return 2
    try:
        with closing(connect_target()) as conn:
            counts = reload_dataset(conn, data_dir, require_without_grid=args.without_grid)
    except (TargetError, ReloadError) as exc:
        print(f"FAIL ETL: {exc}", file=sys.stderr)
        return 1
    except psycopg.Error:
        print("FAIL ETL: PostgreSQL operation failed.", file=sys.stderr)
        return 1
    print(f"ETL OK: {len(counts)} tables, {sum(counts.values())} rows verified.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
