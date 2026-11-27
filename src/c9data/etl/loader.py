"""Reload an existing, local DuckDB dataset into the guarded PostgreSQL target."""

from __future__ import annotations

import hashlib
import json
import stat
from collections.abc import Iterator
from contextlib import ExitStack
from pathlib import Path
from typing import Any

import duckdb
import psycopg
from psycopg.pq import TransactionStatus

from c9data import privacy
from c9data.core.duck import DB_NAME
from c9data.core.tables import PARTICIPANTS
from c9data.etl.mapping import (
    DATASET_SCHEMA, DatasetLayout, MappingError, build_layout, ident, qualified, route_row,
)
from c9data.etl.schema import SchemaError, lock_storage, prepare_reload
from c9data.registry import SOURCES, default_registry

_BATCH = 2048
_COUNTS = "v_row_counts"
_CLEAN = "v_grid_games_clean"
_DUCK_TYPES = {
    "string": "VARCHAR", "int": "BIGINT", "float": "DOUBLE", "bool": "BOOLEAN",
    "date": "DATE", "timestamp": "TIMESTAMP WITH TIME ZONE",
}


class ReloadError(RuntimeError):
    """Safe to display: never contains source values, paths, or driver diagnostics."""


def lock_reload(conn: psycopg.Connection, *, session: bool = False) -> None:
    """Hold the reload lock until transaction end, or until closing the connection for a purge."""
    if conn.info.transaction_status != TransactionStatus.INTRANS:
        raise ReloadError("The reload lock requires an active PostgreSQL transaction.")
    try:
        lock_storage(conn, session=session)
    except psycopg.Error:
        raise ReloadError("Could not acquire the dataset reload lock.") from None


def _fingerprint(path: Path) -> tuple[int, ...]:
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or path.resolve() != path:
        raise ReloadError("Dataset input must use regular local files within its data root.")
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def _require_no_wal(path: Path) -> None:
    try:
        path.with_suffix(path.suffix + ".wal").lstat()
    except FileNotFoundError:
        return
    raise ReloadError("Dataset input must be a finished DuckDB build without a write-ahead log.")


def _discover(source: duckdb.DuckDBPyConnection, *, require_without_grid: bool) -> DatasetLayout:
    catalog = dict(source.execute("""
        select table_name, table_type from information_schema.tables
        where table_catalog = current_database() and table_schema = 'main'
        """).fetchall())
    with_grid = any(name.startswith("grid_") or name == _CLEAN for name in catalog)
    if with_grid and require_without_grid:
        raise ReloadError("Expected a dataset build without GRID.")
    layout = build_layout(with_grid=with_grid, player_crosswalk=PARTICIPANTS.name in catalog)
    expected = set(layout.tables) | {_COUNTS} | ({_CLEAN} if with_grid else set())
    if catalog != dict.fromkeys(expected, "VIEW"):
        raise ReloadError("DuckDB catalog does not contain the complete supported dataset view inventory.")
    return layout


def _input_files(root: Path, layout: DatasetLayout) -> list[Path]:
    registry = default_registry()
    return [root / "processed" / source / f"{spec.name}.parquet"
            for source in SOURCES for spec in registry.specs(source) if spec.name in layout.tables]


def _describe(source: duckdb.DuckDBPyConnection, name: str) -> dict[str, str]:
    columns = source.execute(f"describe main.{ident(name)}").fetchall()
    names = [col[0] for col in columns]
    if privacy.check_columns(names):
        raise ReloadError(f"{name}: forbidden input column.")
    if len(set(names)) != len(names):
        raise ReloadError(f"{name}: duplicate input columns.")
    return {col[0]: col[1] for col in columns}


def _inventory(source: duckdb.DuckDBPyConnection, layout: DatasetLayout) -> dict[str, int]:
    if _describe(source, _COUNTS) != {"table_name": "VARCHAR", "row_count": "BIGINT"}:
        raise ReloadError("Invalid DuckDB v_row_counts shape.")
    counts: dict[str, int] = {}
    for name, count in source.execute(f"select table_name, row_count from main.{_COUNTS}").fetchmany(
        len(layout.tables) + 1
    ):
        if name not in layout.tables or name in counts or count is None or count < 0:
            raise ReloadError("Invalid DuckDB v_row_counts inventory.")
        counts[name] = count
    if counts.keys() != layout.tables.keys():
        raise ReloadError("Incomplete DuckDB v_row_counts inventory.")
    for name, route in layout.tables.items():
        if _describe(source, name) != {col.name: _DUCK_TYPES[col.dtype] for col in route.spec.columns}:
            raise ReloadError(f"{name}: input columns or types do not match the dataset spec.")
    return counts


class _Content:
    """Order-independent row fingerprint; sum rather than XOR retains multiplicities."""

    def __init__(self) -> None:
        self.count = 0
        self.digest = 0

    def add(self, row: tuple[Any, ...]) -> None:
        payload = json.dumps(row, default=lambda value: value.isoformat(), separators=(",", ":")).encode()
        self.digest = (self.digest + int.from_bytes(hashlib.sha256(payload).digest())) % (1 << 256)
        self.count += 1

    def matches(self, other: _Content) -> bool:
        return (self.count, self.digest) == (other.count, other.digest)


def _batches(cursor: Any) -> Iterator[list[tuple[Any, ...]]]:
    while batch := cursor.fetchmany(_BATCH):
        yield batch


def _select(relation: str, columns: list[str]) -> str:
    return f"select {', '.join(map(ident, columns))} from {relation}"


def _target_content(conn: psycopg.Connection, name: str, columns: list[str]) -> _Content:
    result = _Content()
    with conn.cursor(name="c9_etl_parity") as cursor:
        cursor.execute(_select(qualified(DATASET_SCHEMA, name), columns))
        for batch in _batches(cursor):
            for row in batch:
                result.add(row)
    return result


def _copy_table(
    source: duckdb.DuckDBPyConnection, cursor: psycopg.Cursor, layout: DatasetLayout, name: str,
) -> _Content:
    route = layout.tables[name]
    names = route.spec.column_names
    handles = route.spec.columns_of_kind("person_handle")
    result = _Content()
    source.execute(_select(qualified("main", name), names))
    for batch in _batches(source):
        pending = {storage: [] for storage in route.destinations}
        for cells in batch:
            row = dict(zip(names, cells, strict=True))
            if privacy.parenthesised_names(row[col] for col in handles):
                raise ReloadError(f"{name}: forbidden formatted player handle.")
            routed = route_row(route, row)
            normalized = {}
            for storage, values in routed:
                pending[storage].append(values)
                normalized.update(zip(storage.column_names, values, strict=True))
            result.add(tuple(normalized.get(col) for col in names))
        for storage, rows in pending.items():
            if rows:
                columns = ", ".join(map(ident, storage.column_names))
                with cursor.copy(f"copy {storage.sql_name} ({columns}) from stdin") as copy:
                    for row in rows:
                        copy.write_row(row)
    return result


def _verify_clean_view(source: duckdb.DuckDBPyConnection, conn: psycopg.Connection, layout: DatasetLayout) -> None:
    spec = layout.tables["grid_games"].spec
    expected = {col.name: _DUCK_TYPES[col.dtype] for col in spec.columns} | {
        "lp_game_id": "VARCHAR", "blue_team_key": "VARCHAR", "red_team_key": "VARCHAR",
        "winner_team_key": "VARCHAR", "grid_time_delta_s": "DOUBLE",
    }
    if _describe(source, _CLEAN) != expected:
        raise ReloadError(f"{_CLEAN}: unexpected input columns or types.")
    columns = list(expected)
    content = _Content()
    for batch in _batches(source.execute(_select(qualified("main", _CLEAN), columns))):
        for row in batch:
            content.add(row)
    if not content.matches(_target_content(conn, _CLEAN, columns)):
        raise ReloadError(f"{_CLEAN}: PostgreSQL content does not match DuckDB.")


def _transfer(
    conn: psycopg.Connection, source: duckdb.DuckDBPyConnection, layout: DatasetLayout, counts: dict[str, int],
) -> None:
    with conn.cursor() as cursor:
        try:
            prepare_reload(cursor, layout)
            cursor.execute("set local timezone to 'UTC'")
            cursor.execute("set local extra_float_digits to 3")
        except (psycopg.Error, SchemaError):
            raise ReloadError("Could not prepare PostgreSQL dataset storage.") from None
        expected = {}
        for name in layout.tables:
            try:
                content = _copy_table(source, cursor, layout, name)
                if content.count != counts[name]:
                    raise ReloadError(f"{name}: DuckDB rows do not match v_row_counts.")
                expected[name] = content
            except (MappingError, psycopg.IntegrityError):
                raise ReloadError(f"{name}: invalid row value or primary key.") from None
            except (psycopg.Error, duckdb.Error, ValueError, OverflowError):
                raise ReloadError(f"{name}: could not transfer dataset rows.") from None
        cursor.execute("set constraints all immediate")
        for name, route in layout.tables.items():
            if not expected[name].matches(_target_content(conn, name, route.spec.column_names)):
                raise ReloadError(f"{name}: PostgreSQL content does not match DuckDB.")
        actual = cursor.execute(f"select table_name, row_count from dataset.{_COUNTS}").fetchall()
        if len(actual) != len(counts) or dict(actual) != counts:
            raise ReloadError("PostgreSQL v_row_counts does not match DuckDB.")
        if "grid_games" in layout.tables:
            _verify_clean_view(source, conn, layout)


def reload_dataset(
    conn: psycopg.Connection, data_dir: Path, *, require_without_grid: bool = False,
) -> dict[str, int]:
    """Reload from data_dir using a connection from connect_target. Return verified logical counts.

    The purge caller keeps the same session lock across its purge and reload transactions,
    and uses require_without_grid=True to reject any GRID source.
    """
    try:
        with conn.transaction(), ExitStack() as stack:
            lock_reload(conn)
            root = data_dir.resolve()
            path = root / DB_NAME
            _require_no_wal(path)
            files = {path: _fingerprint(path)}
            source = stack.enter_context(duckdb.connect(str(path), read_only=True, config={
                "autoinstall_known_extensions": "false", "autoload_known_extensions": "false", "temp_directory": "",
            }))
            layout = _discover(source, require_without_grid=require_without_grid)
            inputs = _input_files(root, layout)
            files.update((p, _fingerprint(p)) for p in inputs)
            source.execute("set timezone to 'UTC'")
            source.execute("set allowed_paths = ?", [[str(p) for p in inputs]])
            source.execute("set enable_external_access = false")
            source.execute("set lock_configuration = true")
            source.execute("begin transaction")
            counts = _inventory(source, layout)
            _transfer(conn, source, layout, counts)
            # The catalog transaction cannot pin external Parquet files across atomic rebuilds.
            _require_no_wal(path)
            if any(_fingerprint(p) != before for p, before in files.items()):
                raise ReloadError("DuckDB dataset files changed during reload; rebuild or retry.")
            return counts
    except ReloadError:
        raise
    except (duckdb.Error, psycopg.Error, OSError, RuntimeError, ValueError, OverflowError):
        raise ReloadError("Could not read or verify the local dataset reload.") from None
