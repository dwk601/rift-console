#!/usr/bin/env python3
"""Purge GRID from the local PostgreSQL target and rebuild its local dataset without GRID."""

from __future__ import annotations

import argparse
import re
import shutil
import stat
import sys
from contextlib import closing
from pathlib import Path

import duckdb
import psycopg
import pyarrow as pa

from c9data import paths
from c9data.core.build import CORE_DIR, build_core
from c9data.core.duck import build_duckdb, parquet_files
from c9data.dbconn import quiet_driver
from c9data.etl.loader import ReloadError, lock_reload, reload_dataset
from c9data.etl.mapping import build_layout
from c9data.etl.schema import ExternalDependencyError, SchemaError, purge_grid
from c9data.etl.target import TargetError, connect_target


def _check_path(path: Path, device: int, *, directory: bool, required: bool = False) -> bool:
    try:
        info = path.lstat()
    except FileNotFoundError:
        if not required:
            return False
        raise paths.PathsError("Required local dataset directory is missing.") from None
    valid = stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode) and info.st_nlink == 1
    if not valid or info.st_dev != device:
        raise paths.PathsError("Unsafe local dataset path; expected an unlinked file or directory on the data volume.")
    return True


def _check_grid_tree(grid: Path, device: int) -> None:
    for entry in grid.iterdir():
        if entry.is_dir():
            _check_path(entry, device, directory=True, required=True)
            _check_grid_tree(entry, device)
        else:
            _check_path(entry, device, directory=False, required=True)


def _purge_files(p: paths.Paths) -> None:
    # Remove the old catalog first so even an interrupted rebuild cannot reload GRID from it.
    p.duckdb.unlink(missing_ok=True)
    grid = p.processed("grid")
    if grid.exists():
        shutil.rmtree(grid)
    p.manifest.unlink(missing_ok=True)
    for name, route in build_layout(with_grid=True).tables.items():
        if route.mode != "direct":
            (p.processed(CORE_DIR) / f"{name}.parquet").unlink(missing_ok=True)


def _verify_paths(p: paths.Paths) -> None:
    root, starter = p.c9_data_dir, p.stl_data_dir
    if root == starter or root in starter.parents or starter in root.parents:
        raise paths.PathsError("C9_DATA_DIR and STL_DATA_DIR must be disjoint.")
    device = root.stat().st_dev
    processed = p.processed_root
    _check_path(processed, device, directory=True, required=True)
    _check_path(p.duckdb, device, directory=False)
    try:
        p.duckdb.with_suffix(p.duckdb.suffix + ".wal").lstat()
    except FileNotFoundError:
        pass
    else:
        raise paths.PathsError("Finish the current DuckDB build or close its writer before purging GRID.")
    _check_path(p.manifest, device, directory=False)
    for subdir in processed.iterdir():
        if subdir.is_dir() or subdir.is_symlink() or subdir.name in ("grid", CORE_DIR):
            _check_path(subdir, device, directory=True, required=True)
    grid = p.processed("grid")
    if grid.is_dir():
        _check_grid_tree(grid, device)
    for file in parquet_files(processed, with_grid=False):
        _check_path(file, device, directory=False, required=True)
        if not re.fullmatch(r"[a-z_][a-z_0-9]*", file.stem):
            raise paths.PathsError("Invalid local dataset table name.")
    for file in p.processed(CORE_DIR).glob("core_*.parquet"):
        _check_path(file, device, directory=False, required=True)


@quiet_driver()
def main() -> int:
    try:
        p = paths.resolve_paths()
        with closing(connect_target()) as conn:
            with conn.transaction(), conn.cursor() as cur:
                lock_reload(conn, session=True)
                _verify_paths(p)
                purge_grid(cur)
            print("PostgreSQL GRID purge committed.", flush=True)
            try:
                _purge_files(p)
                build_core(p.processed_root, with_grid=False)
                build_duckdb(p.c9_data_dir, with_grid=False)
                counts = reload_dataset(conn, p.c9_data_dir, require_without_grid=True)
            except (OSError, RuntimeError, ValueError, pa.ArrowException, duckdb.Error):
                print("FAIL clean-grid: PostgreSQL GRID purge committed; local rebuild or reload failed.", file=sys.stderr)
                return 1
    except (TargetError, ReloadError) as exc:
        print(f"FAIL clean-grid: {exc}", file=sys.stderr)
        return 1
    except paths.PathsError:
        print("FAIL clean-grid: Unsafe local dataset path; could not verify dataset roots or files.", file=sys.stderr)
        return 1
    except (ExternalDependencyError, psycopg.errors.DependentObjectsStillExist):
        print("FAIL clean-grid: Remove external dependencies on ETL storage before purging GRID.", file=sys.stderr)
        return 1
    except (SchemaError, psycopg.Error):
        print("FAIL clean-grid: PostgreSQL storage operation failed.", file=sys.stderr)
        return 1
    except (OSError, RuntimeError, ValueError):
        print("FAIL clean-grid: could not verify local dataset paths or purge PostgreSQL storage.", file=sys.stderr)
        return 1
    print(f"clean-grid OK: {len(counts)} tables, {sum(counts.values())} rows verified without GRID.")
    return 0


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        self.exit(2, "clean-grid: invalid arguments or missing --yes; see --help.\n")


def cli(argv: list[str] | None = None) -> int:
    parser = _Parser(description=__doc__)
    parser.add_argument("--yes", action="store_true", help="confirm the local database and file purge")
    if not parser.parse_args(argv).yes:
        parser.error("refusing to purge without --yes")
    return main()


if __name__ == "__main__":
    sys.exit(cli())
