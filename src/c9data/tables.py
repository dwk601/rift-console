"""TableSpec and write_table: schema, privacy, primary-key uniqueness, atomic Parquet write."""

from __future__ import annotations

import datetime as dt
import os
import uuid
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq

from c9data import privacy

DTYPES: dict[str, pa.DataType] = {
    "string": pa.string(),
    "int": pa.int64(),
    "float": pa.float64(),
    "bool": pa.bool_(),
    "timestamp": pa.timestamp("us", tz="UTC"),
    "date": pa.date32(),
}
KINDS = frozenset(
    {"id", "team_name", "person_handle", "champion", "patch", "text", "number", "time", "flag"}
)


class TableError(ValueError):
    pass


@dataclass(frozen=True)
class Column:
    name: str
    dtype: str = "string"
    kind: str = "text"
    nullable: bool = True

    def __post_init__(self) -> None:
        if self.dtype not in DTYPES:
            raise TableError(f"column {self.name}: unknown dtype {self.dtype!r}")
        if self.kind not in KINDS:
            raise TableError(f"column {self.name}: unknown kind {self.kind!r}")


@dataclass(frozen=True)
class TableSpec:
    name: str
    columns: tuple[Column, ...]
    primary_key: tuple[str, ...]
    description: str = ""

    def __post_init__(self) -> None:
        names = [c.name for c in self.columns]
        if len(set(names)) != len(names):
            raise TableError(f"{self.name}: duplicate column names")
        missing = [k for k in self.primary_key if k not in names]
        if missing or not self.primary_key:
            raise TableError(f"{self.name}: bad primary key {self.primary_key}")

    @property
    def column_names(self) -> list[str]:
        return [c.name for c in self.columns]

    @property
    def schema(self) -> pa.Schema:
        return pa.schema([pa.field(c.name, DTYPES[c.dtype], nullable=c.nullable) for c in self.columns])

    def columns_of_kind(self, kind: str) -> list[str]:
        return [c.name for c in self.columns if c.kind == kind]


def csv_cell(value: Any) -> str:
    """Canonical text form of a cell for committed CSV samples: NULL is the empty string."""
    if value is None:
        return ""
    if isinstance(value, (dt.datetime, dt.date)):
        return value.isoformat()
    return str(value)


def _to_columns(spec: TableSpec, rows: Iterable[Mapping[str, Any]] | pa.Table) -> dict[str, list[Any]]:
    if isinstance(rows, pa.Table):
        if rows.column_names != spec.column_names:
            raise TableError(f"{spec.name}: columns {rows.column_names} != spec {spec.column_names}")
        return {n: rows.column(n).to_pylist() for n in spec.column_names}
    cols: dict[str, list[Any]] = {n: [] for n in spec.column_names}
    allowed = set(cols)
    for i, r in enumerate(rows):
        extra = set(r) - allowed
        if extra:
            raise TableError(f"{spec.name}: row {i} has unknown columns {sorted(extra)}")
        for n in cols:
            cols[n].append(r.get(n))
    return cols


def validate_rows(spec: TableSpec, cols: Mapping[str, Sequence[Any]]) -> None:
    problems = privacy.check_columns(spec.column_names)
    if problems:
        raise TableError(f"{spec.name}: privacy: " + "; ".join(problems))
    n = len(next(iter(cols.values()))) if cols else 0
    for c in spec.columns:
        if not c.nullable and any(v is None for v in cols[c.name]):
            raise TableError(f"{spec.name}: NULL in non-nullable column {c.name}")
    for k in spec.primary_key:
        if any(v is None for v in cols[k]):
            raise TableError(f"{spec.name}: NULL in primary key column {k}")
    seen: set[tuple[Any, ...]] = set()
    for i in range(n):
        key = tuple(cols[k][i] for k in spec.primary_key)
        if key in seen:
            raise TableError(f"{spec.name}: duplicate primary key at row {i}")
        seen.add(key)


def write_table(spec: TableSpec, rows: Iterable[Mapping[str, Any]] | pa.Table, out_dir: Path) -> Path:
    """Validate then write ``<out_dir>/<spec.name>.parquet`` atomically (temp file in out_dir)."""
    cols = _to_columns(spec, rows)
    validate_rows(spec, cols)
    try:
        table = pa.table({n: pa.array(cols[n], type=DTYPES[c.dtype]) for n, c in zip(spec.column_names, spec.columns)}, schema=spec.schema)
    except (pa.ArrowInvalid, pa.ArrowTypeError) as e:
        raise TableError(f"{spec.name}: {e}") from e
    out_dir.mkdir(parents=True, exist_ok=True)
    final = out_dir / f"{spec.name}.parquet"
    tmp = out_dir / f".{spec.name}.{uuid.uuid4().hex}.tmp"
    try:
        pq.write_table(table, tmp, compression="zstd")
        os.replace(tmp, final)
    finally:
        tmp.unlink(missing_ok=True)
    return final
