"""Cargo query builder, global paging and the single-process lock for lol.fandom.com."""

from __future__ import annotations

import fcntl
import html
import os
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import httpx

from c9data import http
from c9data.sources.leaguepedia import fields as F

MIN_INTERVAL = 3.0
LOCK_NAME = ".lock"
LAST_NAME = ".last_request"


class LockHeld(RuntimeError):
    pass


def build_params(table: str, *, offset: int = 0, count: bool = False, limit: int = F.PAGE_LIMIT) -> dict[str, str]:
    """Query parameters for one page (or the aggregate count) of a table, scoped and allow-listed."""
    cargo, a, order = F.TABLES[table]
    params = {"action": "cargoquery", "format": "json"}
    if table == "tournaments":
        params["tables"] = f"{cargo}={a}"
    else:
        params["tables"] = f"{cargo}={a},Tournaments=T"
        params["join_on"] = f"{a}.OverviewPage=T.OverviewPage"
    params["where"] = F.scope_where("T")
    if count:
        params["fields"] = "COUNT(*)=n"
    else:
        params["fields"] = ",".join(f"{a}.{f}={F.alias(f)}" for f in F.ALLOW[table])
        params["order_by"] = f"{a}.{order}"
        params["limit"] = str(limit)
        params["offset"] = str(offset)
    return params


def clean_row(raw: dict[str, Any]) -> dict[str, Any]:
    """Unescape HTML entities, strip, drop ``__precision`` keys; empty strings stay as ''."""
    out: dict[str, Any] = {}
    for k, v in raw.items():
        if k.endswith("__precision"):
            continue
        out[k] = html.unescape(v).strip() if isinstance(v, str) else v
    return out


def rows_of(body: Any) -> list[dict[str, Any]]:
    if not isinstance(body, dict) or "cargoquery" not in body:
        raise http.ApiError(f"unexpected response shape: {type(body).__name__}")
    return [clean_row(item["title"]) for item in body["cargoquery"]]


class Lock:
    """Exclusive non-blocking flock; a second process fails instead of waiting."""

    def __init__(self, directory: Path):
        self.path = directory / LOCK_NAME
        self._fd: int | None = None

    def __enter__(self) -> Lock:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(self.path, os.O_RDWR | os.O_CREAT, 0o644)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as e:
            os.close(fd)
            raise LockHeld(f"another leaguepedia fetch holds {self.path}") from e
        self._fd = fd
        return self

    def __exit__(self, *exc: object) -> None:
        if self._fd is not None:
            fcntl.flock(self._fd, fcntl.LOCK_UN)
            os.close(self._fd)
            self._fd = None


class StampingTransport(httpx.BaseTransport):
    """Records the wall-clock time of each real request, so the next process also waits."""

    def __init__(self, inner: httpx.BaseTransport, stamp: Path):
        self.inner = inner
        self.stamp = stamp

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        try:
            return self.inner.handle_request(request)
        finally:
            self.stamp.touch()


def wait_for_previous_process(directory: Path, min_interval: float, sleep: Callable[[float], None] = time.sleep) -> float:
    """Sleep so that the first request starts at least ``min_interval`` after the last one of any process."""
    stamp = directory / LAST_NAME
    if not stamp.exists():
        return 0.0
    wait = stamp.stat().st_mtime + min_interval - time.time()
    if wait > 0:
        sleep(wait)
        return wait
    return 0.0


class Cargo:
    """Paged, cached Cargo access through a ThrottledClient."""

    def __init__(self, client: http.ThrottledClient, url: str = F.API_URL):
        self.client = client
        self.url = url
        self.queries = 0

    def page(self, table: str, offset: int) -> list[dict[str, Any]]:
        self.queries += 1
        return rows_of(self.client.get_json(self.url, build_params(table, offset=offset), check=rows_of))

    def count(self, table: str) -> int:
        self.queries += 1
        rows = rows_of(self.client.get_json(self.url, build_params(table, count=True), check=rows_of))
        return int(rows[0]["n"])

    def pages(self, table: str) -> Iterator[list[dict[str, Any]]]:
        """Offset paging with a stable order_by; stops on the first short page."""
        offset = 0
        while True:
            rows = self.page(table, offset)
            if rows:
                yield rows
            if len(rows) < F.PAGE_LIMIT:
                return
            offset += F.PAGE_LIMIT

    def all_rows(self, table: str) -> list[dict[str, Any]]:
        return [r for p in self.pages(table) for r in p]
