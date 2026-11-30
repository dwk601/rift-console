"""Shared validation reads and report entries."""

from __future__ import annotations

import json
from collections.abc import Iterable, Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    import duckdb


@dataclass
class Check:
    name: str
    ok: bool
    detail: str = ""


@dataclass
class SourceReport:
    """Semantic validation results for one source."""

    source: str
    checks: list[Check] = field(default_factory=list)
    counts: dict[str, int] = field(default_factory=dict)
    revisions: dict[str, str] = field(default_factory=dict)

    def invariant(self, name: str, ok: bool, detail: str = "") -> None:
        self.checks.append(Check(name, bool(ok), detail))

    @property
    def ok(self) -> bool:
        return all(c.ok for c in self.checks)

    def to_manifest(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "counts": dict(self.counts),
            "revisions": dict(self.revisions),
            "checks": len(self.checks),
        }


def read_source_record(path: Path, *, optional: bool = False) -> Any:
    return {} if optional and not path.is_file() else json.loads(path.read_text())


def parquet_inventory(directory: Path, names: Iterable[str]) -> tuple[dict[str, Path], list[str]]:
    files = {name: directory / f"{name}.parquet" for name in names}
    return files, [name for name, path in files.items() if not path.is_file()]


def parquet_rows(path: Path) -> list[dict[str, Any]]:
    import pyarrow.parquet as pq

    return pq.read_table(path).to_pylist()


@contextmanager
def parquet_views(files: dict[str, Path]) -> Iterator[duckdb.DuckDBPyConnection]:
    import duckdb

    with closing(duckdb.connect()) as con:
        for name, path in files.items():
            con.execute(f"create view {name} as select * from read_parquet('{path.as_posix()}')")
        yield con


def scalar(con: duckdb.DuckDBPyConnection, sql: str) -> int:
    return int(con.execute(sql).fetchone()[0])
