"""Fetch (or replay from cache) the five Leaguepedia tables and write processed/leaguepedia."""

from __future__ import annotations

import datetime as dt
import json
import os
import shutil
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

from c9data import http
from c9data.paths import Paths, setting
from c9data.sources.leaguepedia import cargo
from c9data.sources.leaguepedia import fields as F
from c9data.sources.leaguepedia import tables as T
from c9data.sources.leaguepedia.normalize import Normalized, normalize
from c9data.tables import write_table

SOURCE = "leaguepedia"
SOURCE_JSON = "_source.json"
RAW_ORDER = ("tournaments", "matches", "games", "players", "picks_bans")


@dataclass
class FetchResult:
    requests: int
    cache_hits: int
    queries: int
    counts: dict[str, int]
    raw_rows: dict[str, int]
    normalized: Normalized


def clear_cache(cache_dir: Path) -> int:
    """Remove cached pages (two-hex shard directories) only; keep the lock and stamp files."""
    n = 0
    for d in cache_dir.iterdir() if cache_dir.is_dir() else []:
        if d.is_dir() and len(d.name) == 2:
            shutil.rmtree(d)
            n += 1
    return n


def fetch_raw(cg: cargo.Cargo) -> tuple[dict[str, list[dict[str, Any]]], dict[str, int]]:
    """Aggregate count, then all pages, per table; paged rows must equal the count."""
    raw: dict[str, list[dict[str, Any]]] = {}
    counts: dict[str, int] = {}
    for table in RAW_ORDER:
        counts[table] = cg.count(table)
        raw[table] = cg.all_rows(table)
        if len(raw[table]) != counts[table]:
            raise RuntimeError(f"{table}: paged {len(raw[table])} rows but COUNT(*) is {counts[table]}")
    return raw, counts


def write_outputs(out_dir: Path, nz: Normalized) -> None:
    write_table(T.TOURNAMENTS, nz.tournaments, out_dir)
    write_table(T.MATCHES, nz.matches, out_dir)
    write_table(T.GAMES, nz.games, out_dir)
    write_table(T.GAME_PLAYERS, nz.players, out_dir)
    write_table(T.DRAFT_ACTIONS, nz.draft, out_dir)


def read_source_json(out_dir: Path) -> dict[str, Any]:
    f = out_dir / SOURCE_JSON
    return json.loads(f.read_text()) if f.is_file() else {}


def cache_fetched_at(cache_dir: Path) -> str | None:
    """When the cache was last filled: the ``.last_request`` stamp, else the newest cache file's mtime."""
    stamp = cache_dir / cargo.LAST_NAME
    if stamp.is_file():
        mtime = stamp.stat().st_mtime
    else:
        times = [f.stat().st_mtime for f in cache_dir.rglob("*.bin")] if cache_dir.is_dir() else []
        if not times:
            return None
        mtime = max(times)
    return dt.datetime.fromtimestamp(mtime, dt.UTC).isoformat(timespec="seconds")


def write_source_json(out_dir: Path, doc: dict[str, Any]) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    tmp = out_dir / f".{SOURCE_JSON}.{uuid.uuid4().hex}.tmp"
    try:
        tmp.write_text(json.dumps(doc, indent=2, sort_keys=True) + "\n")
        os.replace(tmp, out_dir / SOURCE_JSON)
    finally:
        tmp.unlink(missing_ok=True)


def run(
    paths: Paths,
    *,
    offline: bool = False,
    refresh: bool = False,
    transport: httpx.BaseTransport | None = None,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
    min_interval: float = cargo.MIN_INTERVAL,
    now: Callable[[], dt.datetime] = lambda: dt.datetime.now(dt.UTC),
) -> FetchResult:
    cache_dir = paths.cache(SOURCE)
    out_dir = paths.processed(SOURCE)
    if offline and refresh:
        raise ValueError("--offline and --refresh are mutually exclusive")

    def go(client: http.ThrottledClient) -> FetchResult:
        cg = cargo.Cargo(client)
        raw, counts = fetch_raw(cg)
        nz = normalize(raw)
        write_outputs(out_dir, nz)
        return FetchResult(client.requests, client.cache_hits, cg.queries, counts, {k: len(v) for k, v in raw.items()}, nz)

    def make_client(tr: httpx.BaseTransport | None) -> http.ThrottledClient:
        return http.ThrottledClient(
            user_agent=http.user_agent(setting("C9_HTTP_CONTACT")),
            min_interval=min_interval,
            cache_dir=cache_dir,
            transport=tr,
            clock=clock,
            sleep=sleep,
            offline=offline,
        )

    if offline:
        with make_client(transport) as client:
            res = go(client)
    else:
        with cargo.Lock(cache_dir):
            if refresh:
                clear_cache(cache_dir)
            cargo.wait_for_previous_process(cache_dir, min_interval, sleep)
            inner = transport or httpx.HTTPTransport()
            with make_client(cargo.StampingTransport(inner, cache_dir / cargo.LAST_NAME)) as client:
                res = go(client)

    prev = read_source_json(out_dir)
    fetched_at = prev.get("fetched_at")
    if res.requests:
        fetched_at = now().astimezone(dt.UTC).isoformat(timespec="seconds")
    elif not fetched_at:
        fetched_at = cache_fetched_at(cache_dir) or now().astimezone(dt.UTC).isoformat(timespec="seconds")
    write_source_json(
        out_dir,
        {
            "source": "lol.fandom.com Cargo API (Leaguepedia), CC BY-SA 3.0",
            "revision": None,
            "fetched_at": fetched_at,
            "aggregate_counts": res.counts,
            "raw_rows": res.raw_rows,
            "cold_run_queries": res.queries,
            "last_run": {"offline": offline, "requests": res.requests, "cache_hits": res.cache_hits},
            "orphan_pick_bans": res.normalized.orphan_pick_bans,
            "dropped_by_team_filter": res.normalized.dropped,
        },
    )
    return res
