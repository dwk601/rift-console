#!/usr/bin/env python3
"""Export small Leaguepedia and gptilt CSV samples locally; never commit the output."""

from __future__ import annotations

import argparse
import csv
import io
import json
import os
import sys
import uuid
from pathlib import Path

import pyarrow.parquet as pq

from c9data import paths
from c9data.registry import default_registry
from c9data.sources.gptilt.fetch import REVISION_RE
from c9data.tables import TableSpec, csv_cell

N_ROWS = 50
SOURCES = {
    "leaguepedia": ("lp_tournaments", "lp_matches", "lp_games", "lp_game_players", "lp_draft_actions"),
    "gptilt": ("gptilt_tournaments", "gptilt_matches", "gptilt_games"),
}


def _atomic_write(path: Path, text: str) -> None:
    tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        with tmp.open("w", encoding="utf-8", newline="") as fh:
            fh.write(text)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def sample_csv(spec: TableSpec, processed: Path, source: str, n: int = N_ROWS) -> str:
    cols = pq.read_table(processed / source / f"{spec.name}.parquet").select(spec.column_names).to_pydict()
    total = len(cols[spec.column_names[0]])
    keys = sorted(range(total), key=lambda i: tuple(cols[k][i] for k in spec.primary_key))[:n]
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(spec.column_names)
    for i in keys:
        w.writerow([csv_cell(cols[c][i]) for c in spec.column_names])
    return buf.getvalue()


def attribution(p: paths.Paths) -> str:
    notice = p.repo_root / "data" / "samples" / "ATTRIBUTION.md"
    lp = json.loads((p.processed("leaguepedia") / "_source.json").read_text())
    gt = json.loads((p.processed("gptilt") / "_source.json").read_text())
    revision = gt["revision"]
    if not REVISION_RE.fullmatch(revision):
        raise ValueError("gptilt revision must be a commit SHA")
    return (
        notice.read_text(encoding="utf-8")
        + "\n## This local export\n\n"
        f"- Leaguepedia retrieved: {lp['fetched_at'][:10]}\n"
        f"- gptilt retrieved: {gt['downloaded_at'][:10]}, revision `{revision}`\n"
        f"- At most {N_ROWS} rows per table, ordered by primary key; empty cells represent NULL.\n"
    )


def main(argv: list[str] | None = None) -> int:
    argparse.ArgumentParser(description=__doc__).parse_args(argv)
    try:
        p = paths.resolve_paths()
        reg = default_registry()
        out = p.c9_data_dir / "exports" / "samples"
        inputs = {}
        for source, names in SOURCES.items():
            specs = {s.name: s for s in reg.specs(source)}
            inputs.update({name: (source, specs[name]) for name in names})
        for source, spec in inputs.values():
            if not (p.processed(source) / f"{spec.name}.parquet").is_file():
                raise FileNotFoundError("local Leaguepedia and gptilt builds are required; none are shipped")
        files = {f"{name}.csv": sample_csv(spec, p.processed_root, source) for name, (source, spec) in inputs.items()}
        files["ATTRIBUTION.md"] = attribution(p)
        out.mkdir(parents=True, exist_ok=True)
        for name, text in files.items():
            _atomic_write(out / name, text)
    except (paths.PathsError, OSError, KeyError, ValueError, TypeError) as e:
        print(f"FAIL samples: {e}", file=sys.stderr)
        return 1
    print(f"wrote local samples and ATTRIBUTION.md to {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
