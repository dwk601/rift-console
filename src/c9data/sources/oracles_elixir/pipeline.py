"""Fetch (or reuse) the raw CSVs, normalize, write processed/oracles_elixir/*.parquet and _source.json."""

from __future__ import annotations

import datetime as dt
import json
import os
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

from c9data.paths import Paths
from c9data.sources.oracles_elixir import download, normalize
from c9data.sources.oracles_elixir.tables import specs
from c9data.tables import write_table

SOURCE_NAME = "oracles_elixir"
SOURCE_RECORD = "_source.json"


@dataclass
class Result:
    counts: dict[str, int]
    stats: normalize.Stats
    requests: int


def write_source_record(out_dir: Path, doc: dict[str, Any]) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    tmp = out_dir / f".{SOURCE_RECORD}.{uuid.uuid4().hex}.tmp"
    try:
        tmp.write_text(json.dumps(doc, indent=2, sort_keys=True) + "\n")
        os.replace(tmp, out_dir / SOURCE_RECORD)
    finally:
        tmp.unlink(missing_ok=True)


def run(
    paths: Paths,
    *,
    refresh: bool = False,
    offline: bool = False,
    contact: str | None = None,
    transport: httpx.BaseTransport | None = None,
    min_interval: float = 3.0,
) -> Result:
    raw_dir = paths.raw(SOURCE_NAME)
    before = download.read_record(raw_dir)
    files = download.ensure_raw(raw_dir, refresh=refresh, offline=offline, contact=contact, transport=transport,
                                 min_interval=min_interval)
    requests = sum(1 for f in files if before.get(str(f.year), {}).get("sha256") != f.sha256 or refresh)
    problems = download.verify_raw(files)
    if problems:
        raise download.DownloadError("; ".join(problems) + " (use --refresh to re-download)")
    tables, stats = normalize.normalize([(f.year, normalize.read_rows(f.path)) for f in files])
    out_dir = paths.processed(SOURCE_NAME)
    counts: dict[str, int] = {}
    for spec in specs():
        write_table(spec, tables[spec.name], out_dir)
        counts[spec.name] = len(tables[spec.name])
    write_source_record(
        out_dir,
        {
            "source": SOURCE_NAME,
            "normalized_at": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
            "files": {
                str(f.year): {
                    "file_id": f.file_id,
                    "sha256": f.sha256,
                    "size": f.size,
                    "last_modified": f.last_modified,
                    "fetched_at": f.fetched_at,
                }
                for f in files
            },
            "stats": stats.as_dict(),
            "counts": counts,
        },
    )
    return Result(counts, stats, requests)
