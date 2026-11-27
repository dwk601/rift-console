#!/usr/bin/env python3
"""Render or check the data dictionary from TableSpecs without local data."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable
from pathlib import Path

from c9data.registry import default_registry
from c9data.tables import KINDS, TableSpec

REPO = Path(__file__).resolve().parents[1]
DICTIONARY = REPO / ".agents" / "skills" / "dataset" / "references" / "data_dictionary.md"

SOURCES = ("grid", "leaguepedia", "gptilt", "oracles_elixir", "cdragon", "core")
SOURCE_LABELS = {
    "grid": "GRID (proprietary)",
    "leaguepedia": "Leaguepedia",
    "gptilt": "gptilt",
    "oracles_elixir": "Oracle's Elixir",
    "cdragon": "CommunityDragon",
    "core": "Core crosswalks (derived)",
}
KIND_TEXT = {
    "id": "identifier (source key, join key)",
    "team_name": "team name as written by the source",
    "person_handle": "in-game handle (never a real name)",
    "champion": "champion name as written by the source",
    "patch": "patch label",
    "text": "free text or category",
    "number": "count, measure or ordinal",
    "time": "date or timestamp (UTC)",
    "flag": "boolean flag",
}
VIEWS = {
    "v_row_counts": "one row per view: `table_name`, `row_count`.",
    "v_grid_games_clean": "GRID games usable for analysis: finished, 10 players with a character, valid series, "
    "and picks and winner agreeing with Leaguepedia (joined to `core_games`). Present only in builds with GRID.",
}


def all_specs() -> dict[str, list[TableSpec]]:
    reg = default_registry()
    return {s: reg.specs(s) for s in SOURCES}


def render_dictionary(specs: dict[str, list[TableSpec]]) -> str:
    missing = KINDS - set(KIND_TEXT)
    if missing:
        raise SystemExit(f"render_docs.py has no text for column kinds {sorted(missing)}")
    out = [
        "# Data dictionary",
        "",
        "Generated from the table specs (`src/c9data/**/tables.py`) by `scripts/render_docs.py`; do not edit by hand.",
        "This reference describes schemas only; the public checkout includes no local dataset. After a local build, "
        "tables are Parquet files under `$C9_DATA_DIR/processed/<source>/` and views of the same name in "
        "`$C9_DATA_DIR/c9.duckdb`. Inspect live counts in `v_row_counts`.",
        "",
        "Conventions: `NULL` marks a missing value (for example a missed ban); timestamps are UTC; "
        "ids are strings, except CommunityDragon ids (`cdragon_*.id`, `champion_id` columns, integers) and "
        "Oracle's Elixir `participant_id`. "
        "Canonical patch labels use `<major>.<minor>` without zero padding.",
        "",
        "Column kinds:",
        "",
        "| Kind | Meaning |",
        "|---|---|",
        *[f"| `{k}` | {KIND_TEXT[k]} |" for k in sorted(KINDS)],
        "",
    ]
    for source in SOURCES:
        out += [f"## {SOURCE_LABELS[source]}", ""]
        for spec in specs[source]:
            out += [f"### `{spec.name}`", ""]
            if spec.description:
                out += [spec.description, ""]
            out += [
                "Primary key: " + ", ".join(f"`{k}`" for k in spec.primary_key) + f". Columns: {len(spec.columns)}.",
                "",
                "| Column | Type | Kind | Nullable |",
                "|---|---|---|---|",
                *[f"| `{c.name}` | {c.dtype} | {c.kind} | {'yes' if c.nullable else 'no'} |" for c in spec.columns],
                "",
            ]
        if source == "core":
            out += [
                "Builds without GRID (`--without-grid`, `make clean-grid`) drop every column whose name has a `grid` word "
                "from the core tables.",
                "",
            ]
    out += ["## DuckDB views", "", "`c9.duckdb` holds views only (absolute Parquet paths), one per table above, plus:", ""]
    out += [f"- `{n}`: {d}" for n, d in VIEWS.items()]
    return "\n".join(out) + "\n"


def main(argv: list[str] | None = None, out: Callable[[str], None] = print) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--render", action="store_true", help="update the generated dictionary")
    mode.add_argument("--check", action="store_true", help="fail if the generated dictionary is stale")
    args = ap.parse_args(argv)
    expected = render_dictionary(all_specs())
    if args.render:
        DICTIONARY.write_text(expected, encoding="utf-8")
        out(f"rendered {DICTIONARY.name}")
    elif not DICTIONARY.is_file() or DICTIONARY.read_text(encoding="utf-8") != expected:
        out(f"FAIL {DICTIONARY.name} missing or stale: run make docs")
        return 1
    else:
        out("RESULT OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
