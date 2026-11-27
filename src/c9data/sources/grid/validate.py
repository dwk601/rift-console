"""Validation of processed/grid against the local clone's meta tables and feeds."""

from __future__ import annotations

import csv
import json
import os
from collections import Counter
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq

from c9data import privacy
from c9data.validation import SourceReport
from c9data.registry import Context
from c9data.sources.grid import clone, normalize
from c9data.sources.grid import tables as T

MAX_NORMALIZE_SECONDS = 90.0


def _csv_rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def _none(v: str | None) -> str | None:
    return v if v not in (None, "") else None


def _find_jsonl(*roots: Path) -> list[str]:
    hits = []
    for root in roots:
        if not root.is_dir():
            continue
        for dirpath, _dirs, files in os.walk(root):
            hits += [os.path.join(dirpath, f) for f in files if f.endswith(".jsonl")]
    return hits


def _read(proc: Path, spec: T.TableSpec) -> list[dict[str, Any]]:
    return pq.read_table(proc / f"{spec.name}.parquet").to_pylist()


def validate(ctx: Context) -> SourceReport:
    rep = SourceReport("grid")
    proc, stl = ctx.processed, ctx.stl_data_dir
    inv = rep.invariant

    missing = [s.name for s in T.ALL if not (proc / f"{s.name}.parquet").is_file()]
    inv("tables present", not missing, f"missing: {missing}")
    if missing:
        return rep
    data = {s.name: _read(proc, s) for s in T.ALL}
    for s in T.ALL:
        schema = pq.read_schema(proc / f"{s.name}.parquet")
        inv(f"{s.name}: schema equals spec", schema.equals(s.schema))
        keys = [tuple(row[k] for k in s.primary_key) for row in data[s.name]]
        inv(f"{s.name}: primary key unique and non-null",
            len(keys) == len(set(keys)) and all(None not in key for key in keys))
    cols = [n for f in sorted(proc.glob("*.parquet")) for n in pq.read_schema(f).names]
    inv("no personal or externalLinks/PUUID columns", not privacy.check_columns(cols), "; ".join(privacy.check_columns(cols)))

    series, games = data["grid_series"], data["grid_games"]
    teams, players = data["grid_game_teams"], data["grid_game_players"]
    kills, objs, structs, drafts = (
        data["grid_kill_events"], data["grid_objective_events"], data["grid_structure_events"], data["grid_draft_actions"]
    )
    rep.counts = {s.name: len(data[s.name]) for s in T.ALL}

    # --- clone, source info
    src_file = proc / "_source.json"
    src = json.loads(src_file.read_text()) if src_file.is_file() else {}
    inv("_source.json present", bool(src))
    try:
        head = clone.head(stl)
    except Exception as e:  # git missing or not a clone
        head = ""
        inv("GRID clone HEAD readable", False, str(e)[:200])
    if head and src:
        inv("processed data built from the current clone HEAD", src.get("grid_head") == head, f"recorded {str(src.get('grid_head'))[:7]}, clone {head[:7]}")
    rep.revisions = {"grid_head": head[:7] if head else str(src.get("grid_head_short", ""))}
    inv(f"normalize under {MAX_NORMALIZE_SECONDS:.0f}s", float(src.get("normalize_seconds", 1e9)) < MAX_NORMALIZE_SECONDS, f"recorded {src.get('normalize_seconds')}")

    # --- files and meta
    lck = clone.lck_series(stl)
    lck_ids = {r["series_id"] for r in lck}
    gone = clone.missing_feeds(stl, lck)
    inv("every LCK file listed in series.csv exists", not gone, f"{len(gone)} missing")
    inv("series set equals series.csv LCK rows", {r["series_id"] for r in series} == lck_ids)
    inv("no *.jsonl under the data root or the GRID dir", not (hits := _find_jsonl(ctx.c9_data_dir, stl)), f"{len(hits)} found")

    meta_games = [r for r in _csv_rows(stl / "meta" / "games.csv") if r["series_id"] in lck_ids and r.get("title", "lol") == "lol"]
    mg = {r["game_id"]: r for r in meta_games}
    gg = {r["game_id"]: r for r in games}
    inv("game set equals meta/games.csv for LCK series", set(mg) == set(gg), f"meta-only {len(set(mg) - set(gg))}, grid-only {len(set(gg) - set(mg))}")
    both = set(mg) & set(gg)
    inv("winner equals meta", all(_none(mg[g]["winner_team_id"]) == gg[g]["winner_team_id"] for g in both),
        f"{sum(_none(mg[g]['winner_team_id']) != gg[g]['winner_team_id'] for g in both)} differ")
    inv("patch equals meta", all(_none(mg[g]["patch"]) == gg[g]["patch_raw"] for g in both),
        f"{sum(_none(mg[g]['patch']) != gg[g]['patch_raw'] for g in both)} differ")
    inv("finished and session validity equal meta",
        all((mg[g]["finished"] == "True") == bool(gg[g]["finished"]) and (mg[g]["session_valid"] == "True") == bool(gg[g]["series_valid"]) for g in both))

    meta_roster = {
        (r["game_id"], r["player_id"], r["character_id"])
        for r in _csv_rows(stl / "meta" / "rosters.csv")
        if r["series_id"] in lck_ids and r.get("title", "lol") == "lol" and r["character_id"]
    }
    ours = {(r["game_id"], r["player_id"], r["character_id"]) for r in players}
    inv("(game, player, character) set equals meta/rosters.csv", meta_roster == ours,
        f"meta-only {len(meta_roster - ours)}, grid-only {len(ours - meta_roster)}")

    # --- referential integrity and flags
    gids = set(gg)
    for name, rows in (("teams", teams), ("players", players), ("drafts", drafts), ("kills", kills), ("objectives", objs), ("structures", structs)):
        inv(f"{name}: every row has a game", all(r["game_id"] in gids for r in rows))
    n_char = Counter(r["game_id"] for r in players)
    inv("n_players_with_character matches player rows", all(gg[g]["n_players_with_character"] == n_char.get(g, 0) for g in gids))
    inv("two team rows per game", Counter(Counter(r["game_id"] for r in teams).values()) == Counter({2: len(gids)}))
    inv("no 'slayDragon' rows; categories are slay/plate",
        all(r["objective_type"] != "slayDragon" and r["category"] in ("slay", "plate") for r in objs))
    inv("plate rows are turret plates, slay rows are slays",
        all((r["category"] == "plate") == r["objective_type"].startswith("destroyTurretPlate") for r in objs))
    inv("structure types are tower/fortifier/base", {r["structure_type"] for r in structs} <= {"tower", "fortifier", "base"})

    # --- table-level properties
    pk = Counter((r["game_id"], r["killer_player_id"]) for r in kills if r["killer_type"] == "player")
    tk = Counter((r["game_id"], r["killer_team_id"]) for r in kills if r["killer_type"] in ("player", "team"))
    n_pk = sum(pk.get((r["game_id"], r["player_id"]), 0) != (r["kills"] or 0) for r in players)
    inv("per player: kill events equal final kills", n_pk == 0, f"{n_pk} differ")
    n_tk = sum(tk.get((r["game_id"], r["team_id"]), 0) != (r["kills"] or 0) for r in teams)
    inv("per team: player + team kill events equal final kills", n_tk == 0, f"{n_tk} differ")
    sg = Counter((r["game_id"], r["team_id"]) for r in structs)
    inv("per team: structure rows equal final structuresDestroyed", all(sg.get((r["game_id"], r["team_id"]), 0) == (r["structures_destroyed"] or 0) for r in teams))
    inv("draft rows: pick/ban only", {r["action_type"] for r in drafts} <= {"pick", "ban"})

    # --- live properties: re-stream every feed with the extractor's checks
    if gone:
        inv("live re-stream", False, "skipped: feed files missing")
    else:
        ex = normalize.extract_all(stl)
        inv("live: slay/plate counts, kills, structures and draft replay equal the final state", not ex.violations, f"{len(ex.violations)} violations")
        live = {k: len(v) for k, v in ex.rows.items()}
        inv("live extraction row counts equal the parquet tables",
            live == {"series": len(series), "games": len(games), "teams": len(teams), "players": len(players),
                     "drafts": len(drafts), "kills": len(kills), "objectives": len(objs), "structures": len(structs)})

    return rep
