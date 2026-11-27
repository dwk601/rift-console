"""Normalise every LCK feed into processed/grid/*.parquet (single process, streaming)."""

from __future__ import annotations

import json
import os
import time
import uuid
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from c9data.sources.grid import tables as T
from c9data.sources.grid.clone import lck_series
from c9data.sources.grid.feed import FeedError, iter_lines, parse_feed
from c9data.sources.grid.rows import SeriesRows, build_series_rows
from c9data.tables import write_table

SPEC_BY_KEY = {
    "series": T.SERIES,
    "games": T.GAMES,
    "teams": T.GAME_TEAMS,
    "players": T.GAME_PLAYERS,
    "drafts": T.DRAFT_ACTIONS,
    "kills": T.KILL_EVENTS,
    "objectives": T.OBJECTIVE_EVENTS,
    "structures": T.STRUCTURE_EVENTS,
}


@dataclass
class Extraction:
    rows: dict[str, list[dict[str, Any]]] = field(default_factory=lambda: {k: [] for k in SPEC_BY_KEY})
    violations: list[str] = field(default_factory=list)
    counts: Counter = field(default_factory=Counter)
    seconds: float = 0.0
    n_series: int = 0


def extract_all(stl_dir: Path, log: Callable[[str], None] = lambda s: None) -> Extraction:
    """Stream all LCK feeds; return rows plus any property violations (never raises on those)."""
    t0 = time.perf_counter()
    ex = Extraction()
    for r in lck_series(stl_dir):
        path = stl_dir / r["file"]
        try:
            sr: SeriesRows = build_series_rows(r, parse_feed(iter_lines(path)))
        except FeedError as e:
            raise FeedError(f"series {r['series_id']}: {e}") from e
        for k in SPEC_BY_KEY:
            ex.rows[k].extend(getattr(sr, k))
        ex.violations += sr.violations
        ex.counts.update(sr.counts)
        ex.n_series += 1
    ex.seconds = time.perf_counter() - t0
    return ex


def normalize(stl_dir: Path, out_dir: Path, log: Callable[[str], None] = print) -> Extraction:
    ex = extract_all(stl_dir, log)
    if ex.violations:
        shown = "; ".join(ex.violations[:5])
        raise FeedError(f"{len(ex.violations)} extraction property violations, e.g. {shown}")
    for key, spec in SPEC_BY_KEY.items():
        write_table(spec, ex.rows[key], out_dir)
    return ex


def write_source_json(out_dir: Path, doc: dict[str, Any]) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    final = out_dir / "_source.json"
    tmp = out_dir / f"._source.{uuid.uuid4().hex}.tmp"
    try:
        tmp.write_text(json.dumps(doc, indent=2, sort_keys=True) + "\n")
        os.replace(tmp, final)
    finally:
        tmp.unlink(missing_ok=True)
    return final
