"""Validate processed/cdragon (reads processed/cdragon only; writes nothing)."""

from __future__ import annotations

import re
from collections import Counter, defaultdict

import pyarrow.parquet as pq

from c9data.registry import Context
from c9data.sources.cdragon import common
from c9data.sources.cdragon.tables import specs
from c9data.validation import SourceReport, read_source_record

_URL_RE = re.compile(rf"^{re.escape(common.BASE_URL)}/[^/?#]+/(?:{re.escape(common.GAME_DATA)}/)?[a-z-]+\.json$")


def validate(ctx: Context) -> SourceReport:
    rep = SourceReport("cdragon")
    d = ctx.processed
    src_f = d / "_source.json"
    rep.invariant("_source.json present", src_f.is_file(), str(src_f))
    if not src_f.is_file():
        return rep
    src = read_source_record(src_f)

    tables: dict[str, list[dict]] = {}
    for spec in specs():
        f = d / f"{spec.name}.parquet"
        ok = f.is_file()
        rep.invariant(f"{spec.name} present", ok)
        if not ok:
            return rep
        t = pq.read_table(f)
        rep.invariant(f"{spec.name} schema", t.schema.equals(spec.schema), "columns differ from spec")
        tables[spec.name] = t.to_pylist()
        rep.counts[spec.name] = t.num_rows
        keys = [(r["patch"], r["id"]) for r in tables[spec.name]]
        rep.invariant(f"{spec.name} key unique", len(keys) == len(set(keys)))

    patches = set(src.get("patches", []))
    rep.invariant("patch list non-empty", bool(patches))
    for name, rows in tables.items():
        missing = patches - {r["patch"] for r in rows}
        rep.invariant(f"{name} covers every patch", not missing, f"missing {sorted(missing)}")
        extra = {r["patch"] for r in rows} - patches
        rep.invariant(f"{name} has no unlisted patch", not extra, f"extra {sorted(extra)}")

    names: dict[str, Counter] = defaultdict(Counter)
    for r in tables["cdragon_champions"]:
        if r["is_standard"]:
            names[r["patch"]][r["name"]] += 1
    dup = [(p, n) for p, c in names.items() for n, k in c.items() if k > 1 or not n]
    rep.invariant("champion names unique per patch (standard ids)", not dup, str(dup[:3]))

    by_name: dict[tuple[str, str], list[dict]] = defaultdict(list)
    bad_sr = 0
    for r in tables["cdragon_items"]:
        bad_sr += r["is_sr"] != (r["id"] < 10_000)
        if isinstance(r["name"], str) and r["name"].strip():
            by_name[(r["patch"], r["name"])].append(r)
    bad_canon = sum(
        sorted(rows, key=lambda r: r["id"])[0]["is_name_canonical"] is not True
        or sum(1 for r in rows if r["is_name_canonical"]) != 1
        for rows in by_name.values()
    )
    nameless = sum(1 for r in tables["cdragon_items"] if r["is_name_canonical"] and not (r["name"] or "").strip())
    rep.invariant("item is_sr flag follows id < 10000", bad_sr == 0, f"{bad_sr} wrong")
    rep.invariant("item name resolves to lowest id (deterministic)", bad_canon == 0 and nameless == 0, f"{bad_canon} names wrong")

    urls = src.get("urls", [])
    bad_urls = [u for u in urls if not _URL_RE.match(u) or u.rsplit("/", 1)[-1] not in common.ALLOWED_BASENAMES]
    rep.invariant("only listed files requested, no directory listing", bool(urls) and not bad_urls, str(bad_urls[:3]))
    exp_urls = len(patches) * len(common.ALL_FILES)
    rep.invariant("one url per patch and file", len(urls) == len(set(urls)) == exp_urls, f"{len(urls)} vs {exp_urls}")

    latest_version = str(src.get("latest_version", ""))
    latest_patch = str(src.get("latest_patch", ""))
    ok = bool(common.VERSION_RE.match(latest_version)) and (
        latest_version.startswith(latest_patch + ".") or latest_version == latest_patch
    )
    rep.invariant("latest resolved to a version", ok and latest_patch in patches, f"{latest_version!r} -> {latest_patch!r}")
    rep.revisions["latest"] = latest_version

    rep.invariant("source record counts equal tables", src.get("counts") == rep.counts)
    standard_patches = {r["patch"] for r in tables["cdragon_champions"] if r["is_standard"]}
    rep.invariant("every patch has standard champions", patches <= standard_patches)
    return rep
