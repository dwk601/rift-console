"""Download the pinned gptilt parquet files, then normalize them into processed tables."""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import re
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq

from c9data import http
from c9data.paths import Paths
from c9data.sources.gptilt.normalize import normalize
from c9data.sources.gptilt.tables import BY_NAME, DEFAULT_REVISION, HF_REPO, RAW_FILES
from c9data.tables import write_table

SOURCE = "gptilt"
REVISION_RE = re.compile(r"^[0-9a-f]{40}$")
RAW_MARKER = "_revision.json"
SOURCE_JSON = "_source.json"


class FetchError(RuntimeError):
    pass


def resolve_url(revision: str, kind: str) -> str:
    return f"https://huggingface.co/datasets/{HF_REPO}/resolve/{revision}/{RAW_FILES[kind]}"


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def atomic_write(path: Path, data: bytes) -> None:
    tmp = path.parent / f".{path.name}.{uuid.uuid4().hex}.tmp"
    try:
        tmp.write_bytes(data)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def raw_is_current(raw_dir: Path, revision: str) -> dict[str, Any] | None:
    """Return the raw marker when every file is present at this revision with a matching sha256."""
    marker = raw_dir / RAW_MARKER
    if not marker.is_file():
        return None
    info = json.loads(marker.read_text())
    if info.get("revision") != revision:
        return None
    for kind in RAW_FILES:
        f = raw_dir / f"{kind}.parquet"
        if not f.is_file() or sha256_file(f) != info.get("files", {}).get(kind, {}).get("sha256"):
            return None
    return info


def download(client: http.ThrottledClient, raw_dir: Path, revision: str, now: dt.datetime) -> dict[str, Any]:
    raw_dir.mkdir(parents=True, exist_ok=True)
    marker = raw_dir / RAW_MARKER
    marker.unlink(missing_ok=True)  # a half-replaced raw dir must never look current
    files: dict[str, Any] = {}
    for kind in RAW_FILES:
        body = client.get_bytes(resolve_url(revision, kind), use_cache=False)
        dest = raw_dir / f"{kind}.parquet"
        atomic_write(dest, body)
        files[kind] = {"sha256": hashlib.sha256(body).hexdigest(), "bytes": len(body)}
    info = {
        "repo": HF_REPO,
        "revision": revision,
        "downloaded_at": now.astimezone(dt.UTC).isoformat(timespec="seconds"),
        "files": files,
    }
    atomic_write(marker, (json.dumps(info, indent=2, sort_keys=True) + "\n").encode())
    return info


def read_raw(raw_dir: Path, kind: str) -> list[dict[str, Any]]:
    return pq.read_table(raw_dir / f"{kind}.parquet").to_pylist()


def run(
    paths: Paths,
    *,
    revision: str = DEFAULT_REVISION,
    offline: bool = False,
    force: bool = False,
    contact: str | None = None,
    min_interval: float = 1.0,
    transport: Any = None,
    now: Callable[[], dt.datetime] = lambda: dt.datetime.now(dt.UTC),
    out: Callable[[str], None] = print,
) -> dict[str, Any]:
    if not REVISION_RE.match(revision):
        raise FetchError(f"--revision must be a 40-character commit sha, got {revision!r}")
    raw_dir = paths.raw(SOURCE)
    out_dir = paths.processed(SOURCE)
    requests = 0
    info = raw_is_current(raw_dir, revision)
    if info is None or force:
        if offline:
            raise FetchError(f"--offline: no raw gptilt files at revision {revision} in {raw_dir}")
        with http.ThrottledClient(
            user_agent=http.user_agent(contact), min_interval=min_interval, transport=transport
        ) as client:
            info = download(client, raw_dir, revision, now())
            requests = client.requests
    out(f"gptilt revision {revision[:8]}: requests={requests}")

    result = normalize(*(read_raw(raw_dir, k) for k in RAW_FILES))
    rows = {"tournaments": result.tournaments, "matches": result.matches, "games": result.games}
    for kind, spec in BY_NAME.items():
        write_table(spec, rows[kind], out_dir)
        out(f"{spec.name}: {len(rows[kind])} rows")
    raw_rows = {
        kind: {**info["files"][kind], "rows": pq.ParquetFile(raw_dir / f"{kind}.parquet").metadata.num_rows}
        for kind in RAW_FILES
    }
    source = {
        "source": SOURCE,
        "repo": HF_REPO,
        "revision": revision,
        "downloaded_at": info["downloaded_at"],
        "files": raw_rows,
        "stats": result.stats,
    }
    atomic_write(out_dir / SOURCE_JSON, (json.dumps(source, indent=2, sort_keys=True) + "\n").encode())
    out(f"scope: {result.stats['scope_games_before_team_filter']} games before team filter, {result.stats['scope_games']} after")
    return {"requests": requests, **source}
