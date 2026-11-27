"""Download Oracle's Elixir yearly CSVs by Google Drive file id into raw/oracles_elixir/.

Each file is fetched once; later runs reuse it unless ``refresh`` is set. The sha256,
size, ``last-modified`` and fetch time of every file are recorded in ``_raw.json``
(the raw directory's own record, written beside the files).
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import time
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

import httpx

from c9data.http import user_agent

YEARS = (2025, 2026)
# Drive file ids of the yearly files in the public Oracle's Elixir folder.
FILE_IDS: Mapping[int, str] = {
    2025: "1v6LRphp2kYciU4SXp0PCjEMuev1bDejc",
    2026: "1hnpbrUpBMS1TZI7IovfpKeZfWJH1Aptm",
}
DOWNLOAD_URL = "https://drive.usercontent.google.com/download"
RECORD_NAME = "_raw.json"


class DownloadError(RuntimeError):
    pass


def file_name(year: int) -> str:
    return f"{year}_LoL_esports_match_data_from_OraclesElixir.csv"


@dataclass(frozen=True)
class RawFile:
    year: int
    path: Path
    file_id: str
    sha256: str
    size: int
    last_modified: str | None
    fetched_at: str


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def read_record(raw_dir: Path) -> dict[str, dict]:
    f = raw_dir / RECORD_NAME
    return json.loads(f.read_text()) if f.is_file() else {}


def _write_record(raw_dir: Path, record: Mapping[str, dict]) -> None:
    tmp = raw_dir / f".{RECORD_NAME}.{uuid.uuid4().hex}.tmp"
    try:
        tmp.write_text(json.dumps(record, indent=2, sort_keys=True) + "\n")
        os.replace(tmp, raw_dir / RECORD_NAME)
    finally:
        tmp.unlink(missing_ok=True)


def _fetch(
    client: httpx.Client, file_id: str, dest: Path, tries: int, sleep: Callable[[float], None]
) -> tuple[str, int, str | None]:
    """Stream one file to ``dest`` (a temp path); return (sha256, size, last-modified)."""
    for attempt in range(1, tries + 1):
        h = hashlib.sha256()
        size = 0
        try:
            with client.stream("GET", DOWNLOAD_URL, params={"id": file_id, "export": "download", "confirm": "t"}) as r:
                if r.status_code >= 500 or r.status_code == 429:
                    raise httpx.HTTPError(f"HTTP {r.status_code}")
                if r.status_code != 200:
                    raise DownloadError(f"HTTP {r.status_code} for Drive file")
                if "text/html" in r.headers.get("content-type", ""):
                    raise DownloadError("Drive returned an HTML page instead of the CSV")
                with dest.open("wb") as out:
                    for chunk in r.iter_bytes(1 << 20):
                        h.update(chunk)
                        size += len(chunk)
                        out.write(chunk)
                expected = r.headers.get("content-length")
                if expected is not None and int(expected) != size:
                    raise httpx.HTTPError("short read")
                return h.hexdigest(), size, r.headers.get("last-modified")
        except httpx.HTTPError:
            if attempt == tries:
                raise
            sleep(10.0 * attempt)
    raise AssertionError("unreachable")


def ensure_raw(
    raw_dir: Path,
    *,
    refresh: bool = False,
    offline: bool = False,
    contact: str | None = None,
    transport: httpx.BaseTransport | None = None,
    sleep: Callable[[float], None] = time.sleep,
    min_interval: float = 3.0,
    now: Callable[[], dt.datetime] = lambda: dt.datetime.now(dt.UTC),
) -> list[RawFile]:
    """Return the raw files, downloading each missing one (or all with ``refresh``)."""
    raw_dir.mkdir(parents=True, exist_ok=True)
    record = read_record(raw_dir)
    files: list[RawFile] = []
    client: httpx.Client | None = None
    downloaded = False
    try:
        for year in YEARS:
            path = raw_dir / file_name(year)
            have = path.is_file() and str(year) in record
            if have and not refresh:
                rec = record[str(year)]
            elif offline:
                raise DownloadError(f"--offline and {path.name} is not in raw/")
            else:
                if client is None:
                    client = httpx.Client(
                        headers={"User-Agent": user_agent(contact)}, transport=transport, timeout=120.0, follow_redirects=True
                    )
                if downloaded:
                    sleep(min_interval)
                tmp = raw_dir / f".{path.name}.{uuid.uuid4().hex}.tmp"
                try:
                    sha, size, lm = _fetch(client, FILE_IDS[year], tmp, 3, sleep)
                    os.replace(tmp, path)
                finally:
                    tmp.unlink(missing_ok=True)
                downloaded = True
                rec = {
                    "file_id": FILE_IDS[year],
                    "sha256": sha,
                    "size": size,
                    "last_modified": lm,
                    "fetched_at": now().isoformat(timespec="seconds"),
                }
                record[str(year)] = rec
                _write_record(raw_dir, record)
            files.append(
                RawFile(year, path, rec["file_id"], rec["sha256"], rec["size"], rec.get("last_modified"), rec["fetched_at"])
            )
    finally:
        if client is not None:
            client.close()
    return files


def verify_raw(files: list[RawFile]) -> list[str]:
    """Problems: a raw file whose size or sha256 differs from its record."""
    out = []
    for f in files:
        if f.path.stat().st_size != f.size:
            out.append(f"{f.path.name}: size differs from record")
        elif _sha256(f.path) != f.sha256:
            out.append(f"{f.path.name}: sha256 differs from record")
    return out
