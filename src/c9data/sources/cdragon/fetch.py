"""Fetch raw CommunityDragon JSON per patch, then normalize to processed parquet.

Only the five data files and content-metadata.json are requested per patch
directory; directory listings are never requested. Frozen patch directories are
fetched once (raw files are reused); ``latest`` is refetched each run.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import uuid
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from c9data import paths
import httpx

from c9data.http import ApiError, CacheMiss, ThrottledClient, user_agent
from c9data.sources.cdragon import common, normalize
from c9data.sources.cdragon.tables import specs
from c9data.tables import write_table


def _atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.parent / f".{path.name}.{uuid.uuid4().hex}.tmp"
    try:
        tmp.write_bytes(data)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def parse_patch_args(values: Sequence[str] | None) -> list[str]:
    out: list[str] = []
    for v in values or []:
        for tok in v.replace(",", " ").split():
            if not common.PATCH_ARG_RE.match(tok):
                raise ValueError(f"bad patch {tok!r}: expected <major>.<minor>, e.g. 16.4")
            out.append(normalize.patch_from_version(tok)[0])
    return out


def fetch_dir(client: ThrottledClient, raw_root: Path, dir_name: str, *, refresh: bool) -> None:
    """Ensure all six raw files of one patch directory are on disk."""
    for stem in common.ALL_FILES:
        f = raw_root / dir_name / f"{stem}.json"
        if f.is_file() and f.stat().st_size > 0 and not refresh:
            continue
        body = client.get_bytes(common.url_for(dir_name, stem), use_cache=False)
        json.loads(body)  # reject non-JSON before it lands on disk
        _atomic_write(f, body)


def read_json(raw_root: Path, dir_name: str, stem: str) -> Any:
    return json.loads((raw_root / dir_name / f"{stem}.json").read_bytes())


def resolve_latest(raw_root: Path) -> tuple[str, str, int, int]:
    """(version, patch, major, minor) of raw/latest/content-metadata.json."""
    version = str(read_json(raw_root, common.LATEST, common.META_FILE)["version"])
    patch, major, minor = normalize.patch_from_version(version)
    return version, patch, major, minor


def plan(extra: Sequence[str], latest_patch: str) -> list[tuple[str, str]]:
    """[(patch, dir)] sorted by patch; latest is added unless a listed patch equals it."""
    patches = sorted({*common.DEFAULT_PATCHES, *extra}, key=common.patch_sort_key)
    out = [(p, p) for p in patches]
    if latest_patch not in patches:
        out.append((latest_patch, common.LATEST))
    return sorted(out, key=lambda t: common.patch_sort_key(t[0]))


def dedupe(table: str, rows: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], int]:
    """Drop repeated (patch, id) rows that are identical in every kept column; differing repeats raise."""
    seen: dict[tuple[Any, Any], dict[str, Any]] = {}
    out: list[dict[str, Any]] = []
    for r in rows:
        k = (r["patch"], r["id"])
        if k not in seen:
            seen[k] = r
            out.append(r)
        elif seen[k] != r:
            raise ValueError(f"{table}: conflicting rows for patch {k[0]} id {k[1]}")
    return out, len(rows) - len(out)


def build(raw_root: Path, out_dir: Path, targets: list[tuple[str, str]]) -> tuple[dict[str, int], dict[str, int]]:
    rows: dict[str, list[dict[str, Any]]] = {name: [] for name, _ in normalize.BUILDERS.values()}
    for patch, dir_name in targets:
        version = str(read_json(raw_root, dir_name, common.META_FILE)["version"])
        ph = normalize.patch_from_version(version)
        if ph[0] != patch:
            raise ValueError(f"{dir_name}: content version {version!r} is patch {ph[0]}, expected {patch}")
        for stem, (table, fn) in normalize.BUILDERS.items():
            rows[table].extend(fn(read_json(raw_root, dir_name, stem), ph, dir_name))
    counts: dict[str, int] = {}
    dropped: dict[str, int] = {}
    for spec in specs():
        kept, n_dropped = dedupe(spec.name, rows[spec.name])
        write_table(spec, kept, out_dir)
        counts[spec.name] = len(kept)
        dropped[spec.name] = n_dropped
    return counts, dropped


def file_hashes(raw_root: Path, targets: list[tuple[str, str]]) -> dict[str, dict[str, str]]:
    return {
        d: {s: hashlib.sha256((raw_root / d / f"{s}.json").read_bytes()).hexdigest() for s in common.ALL_FILES}
        for _, d in targets
    }


def write_source(out_dir: Path, doc: dict[str, Any]) -> None:
    _atomic_write(out_dir / "_source.json", (json.dumps(doc, indent=2, sort_keys=True) + "\n").encode())


def run(
    p: paths.Paths,
    extra: Sequence[str],
    *,
    offline: bool,
    client: ThrottledClient | None = None,
    now: dt.datetime | None = None,
) -> dict[str, Any]:
    raw_root, out_dir = p.raw("cdragon"), p.processed("cdragon")
    own = client is None
    if client is None:
        client = ThrottledClient(
            user_agent=user_agent(paths.setting("C9_HTTP_CONTACT")), min_interval=1.0, backoff_base=10.0, offline=offline
        )
    try:
        if not offline:
            fetch_dir(client, raw_root, common.LATEST, refresh=True)
        version, latest_patch, _, _ = resolve_latest(raw_root)
        targets = plan(extra, latest_patch)
        if not offline:
            for _, d in targets:
                if d != common.LATEST:
                    fetch_dir(client, raw_root, d, refresh=False)
        counts, dropped = build(raw_root, out_dir, targets)
        prev_f = out_dir / "_source.json"
        prev = json.loads(prev_f.read_text()) if prev_f.is_file() else {}
        fetched_at = prev.get("fetched_at") if offline and prev else None
        doc = {
            "source": "cdragon",
            "fetched_at": fetched_at or (now or dt.datetime.now(dt.UTC)).isoformat(timespec="seconds"),
            "latest_version": version,
            "latest_patch": latest_patch,
            "patches": [t[0] for t in targets],
            "dirs": {t[0]: t[1] for t in targets},
            "urls": [common.url_for(d, s) for _, d in targets for s in common.ALL_FILES],
            "sha256": file_hashes(raw_root, targets),
            "requests_this_run": client.requests,
            "counts": counts,
            "duplicate_rows_dropped": dropped,
        }
        write_source(out_dir, doc)
        return doc
    finally:
        if own:
            client.close()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Fetch CommunityDragon static data per patch.")
    ap.add_argument("--patches", action="append", help="extra patches, e.g. '16.4,16.12' (repeatable)")
    ap.add_argument("--offline", action="store_true", help="no requests; rebuild processed tables from raw")
    args = ap.parse_args(argv)
    try:
        extra = parse_patch_args(args.patches)
        p = paths.resolve_paths()
        doc = run(p, extra, offline=args.offline)
    except (ValueError, OSError, paths.PathsError, ApiError, CacheMiss, httpx.HTTPError) as e:
        print(f"FAIL {type(e).__name__}: {e}")
        return 2
    print(
        f"cdragon: {len(doc['patches'])} patch sets, latest={doc['latest_version']}, "
        f"requests={doc['requests_this_run']}, rows={sum(doc['counts'].values())}"
    )
    return 0
