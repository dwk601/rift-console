"""Semantic validation for the core_* tables and c9.duckdb. Reads processed/* and the DuckDB file only."""

from __future__ import annotations

import subprocess
import sys
import tempfile
from collections import defaultdict
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq

from c9data.validation import SourceReport
from c9data.core import tables as T
from c9data.core.build import GRID_WINDOW_S, PATCHES_HINT, SIDE_OF_LP, SOURCE_DIRS
from c9data.core.duck import DB_NAME, parquet_files
from c9data.names import norm_key, strip_name
from c9data.patch import parse_patch
from c9data.privacy import parenthesised_names
from c9data.registry import Context

# As measured 2026-11-24. Every core number depends on Leaguepedia and Oracle's Elixir, which have no pin, so
# these are reported as DRIFT only; the invariants above (set differences, match and winner rates) are the gates.
MIN_MATCH_RATE = 0.99


def _rows(root: Path, source: str, table: str) -> list[dict[str, Any]]:
    return pq.read_table(root / SOURCE_DIRS[source] / f"{table}.parquet").to_pylist()


def validate(ctx: Context) -> SourceReport:
    rep = SourceReport("core")
    root = ctx.c9_data_dir / "processed"
    core_dir = ctx.processed
    games_file = core_dir / "core_games.parquet"
    rep.invariant("core_games present", games_file.is_file(), f"{games_file}: run scripts/build_core.py")
    if not games_file.is_file():
        return rep
    with_grid = "grid_game_id" in pq.read_schema(games_file).names
    has_participants = (core_dir / "core_game_participants.parquet").is_file()
    rep.invariant(
        "GRID presence matches how core was built",
        with_grid == (root / "grid").is_dir(),
        f"core built {'with' if with_grid else 'without'} GRID but processed/grid {'is absent' if with_grid else 'exists'}: rebuild core",
    )
    specs = T.specs_for(with_grid=with_grid, player_crosswalk=has_participants)
    tabs: dict[str, list[dict[str, Any]]] = {}
    for spec in specs:
        f = core_dir / f"{spec.name}.parquet"
        ok = f.is_file()
        rep.invariant(f"{spec.name} present", ok, str(f))
        if not ok:
            continue
        schema = pq.read_schema(f)
        rep.invariant(f"{spec.name} schema", schema.equals(spec.schema), "schema differs from TableSpec")
        tabs[spec.name] = pq.read_table(f).to_pylist()
        rep.counts[spec.name] = len(tabs[spec.name])
        keys = [tuple(r[k] for k in spec.primary_key) for r in tabs[spec.name]]
        rep.invariant(f"{spec.name} keys unique", len(set(keys)) == len(keys), f"{len(keys) - len(set(keys))} duplicates")
    extra = sorted(p.name for p in core_dir.glob("core_*.parquet") if p.stem not in {s.name for s in specs})
    rep.invariant("no unexpected core table", not extra, str(extra))
    if len(tabs) != len(specs):
        return rep

    try:
        src = {
            "lp_games": _rows(root, "lp", "lp_games"),
            "lp_players": _rows(root, "lp", "lp_game_players"),
            "lp_draft": _rows(root, "lp", "lp_draft_actions"),
            "gp": _rows(root, "gptilt", "gptilt_games"),
            "oe_games": _rows(root, "oe", "oe_games"),
            "oe_teams": _rows(root, "oe", "oe_game_teams"),
            "oe_players": _rows(root, "oe", "oe_game_players"),
            "cd": _rows(root, "cdragon", "cdragon_champions"),
        }
        if with_grid:
            src["grid_games"] = _rows(root, "grid", "grid_games")
            src["grid_players"] = _rows(root, "grid", "grid_game_players")
            src["grid_draft"] = _rows(root, "grid", "grid_draft_actions")
    except (FileNotFoundError, OSError) as e:
        rep.invariant("source tables readable", False, str(e)[:200])
        return rep

    games = tabs["core_games"]
    core_by = {g["game_id"]: g for g in games}
    lp_ids = {g["game_id"] for g in src["lp_games"]}
    rep.invariant("one core game per Leaguepedia game", set(core_by) == lp_ids and len(games) == len(lp_ids))

    # ---- source keys: missing source rows have no crosswalk; present rows use the exact join keys
    lp_by_id = {g["game_id"]: g for g in src["lp_games"]}
    gp_set = {g["game_id"] for g in src["gp"]}
    oe_set = {g["game_id"] for g in src["oe_games"]}
    rep.invariant(
        "core crosswalk keys agree with the source games",
        set(core_by) == lp_ids and all(
            g["gptilt_game_id"] == (gid if gid in gp_set else None)
            and g["riot_platform_game_id"] == lp_by_id[gid]["riot_platform_game_id"]
            and g["oe_game_id"] == (g["riot_platform_game_id"] if g["riot_platform_game_id"] in oe_set else None)
            for gid, g in core_by.items()
        ),
    )

    # ---- patches: every game of every source resolves to a cdragon snapshot; sources agree
    cd_patches = {r["patch"] for r in src["cd"]}
    seen_patches: dict[str, set[str]] = defaultdict(set)
    bad_shape: list[str] = []
    patch_of: dict[str, dict[str, str | None]] = defaultdict(dict)
    for name, rows, gcol, pcol in (
        ("leaguepedia", src["lp_games"], "game_id", "patch_canonical"),
        ("gptilt", src["gp"], "game_id", "patch"),
        ("oracles_elixir", src["oe_games"], "game_id", "patch"),
        *((("grid", src["grid_games"], "game_id", "patch"),) if with_grid else ()),
    ):
        for r in rows:
            try:
                p = parse_patch(r[pcol])
            except ValueError:
                bad_shape.append(f"{name}:{r[pcol]}")
                continue
            if p:
                seen_patches[name].add(p.canonical)
                patch_of[name][r[gcol]] = p.canonical
    rep.invariant("every game patch parses", not bad_shape, str(bad_shape[:3]))
    missing = sorted({p for s in seen_patches.values() for p in s} - cd_patches)
    rep.invariant("every game patch resolves to a cdragon_* snapshot", not missing, f"missing {missing}; {PATCHES_HINT}")
    rep.invariant("core_patches covers cdragon and game patches",
                  {r["patch"] for r in tabs["core_patches"]} == cd_patches | {p for s in seen_patches.values() for p in s})
    rep.invariant("core_games.patch equals the Leaguepedia patch", all(patch_of["leaguepedia"].get(g["game_id"]) == g["patch"] for g in games))
    for other, idof in (("gptilt", lambda g: g["gptilt_game_id"]), ("oracles_elixir", lambda g: g["oe_game_id"])):
        bad = sum(1 for g in games if idof(g) and patch_of[other].get(idof(g)) != g["patch"])
        rep.invariant(f"{other} patch equals core patch", bad == 0, f"{bad} games differ")
    n_core_patch_games = sum(r["n_games"] for r in tabs["core_patches"])
    n_patched = sum(1 for g in games if g["patch"] is not None)
    rep.invariant("core_patches game counts add up (games without a patch excluded)", n_core_patch_games == n_patched, f"{n_core_patch_games} vs {n_patched}")

    # ---- champions
    cd_ids = {r["id"] for r in src["cd"] if r["is_standard"] and 0 < r["id"] < 10_000}
    champ_rows = tabs["core_champions"]
    rep.invariant("core_champions equals the standard cdragon ids", {r["champion_id"] for r in champ_rows} == cd_ids)
    by_source: dict[str, dict[str, int]] = defaultdict(dict)
    for r in tabs["core_champion_aliases"]:
        by_source[r["source"]][r["alias"]] = r["champion_id"]
    rep.invariant("champion alias ids exist in core_champions", all(r["champion_id"] in cd_ids for r in tabs["core_champion_aliases"]))
    fold: dict[str, set[int]] = defaultdict(set)
    for r in tabs["core_champion_aliases"]:
        fold[r["alias"].casefold()].add(r["champion_id"])
    amb = sorted(a for a, v in fold.items() if len(v) > 1)
    rep.invariant("each champion alias maps to exactly one champion", not amb, str(amb[:5]))
    unresolved: list[str] = []

    def champ_ok(source: str, name: str | None) -> None:
        n = strip_name(name)
        if n is not None and n not in by_source[source]:
            unresolved.append(f"{source}:{n}")

    for r in src["lp_players"]:
        champ_ok("leaguepedia", r["champion"])
    for r in src["lp_draft"]:
        champ_ok("leaguepedia", r["champion"])
    for r in src["gp"]:
        for s in ("blue", "red"):
            for i in range(1, 6):
                champ_ok("gptilt", r[f"picks_{s}_{i}"])
                champ_ok("gptilt", r[f"bans_{s}_{i}"])
    for r in src["oe_players"]:
        champ_ok("oracles_elixir", r["champion"])
    for r in src["oe_teams"]:
        for i in range(1, 6):
            champ_ok("oracles_elixir", r[f"ban{i}"])
            champ_ok("oracles_elixir", r[f"pick{i}"])
    if with_grid:
        for r in src["grid_players"]:
            champ_ok("grid", r["character_name"])
        for r in src["grid_draft"]:
            champ_ok("grid", r["character_name"])
    rep.invariant("every non-null champion in every source resolves to a cdragon champion", not unresolved, f"{len(unresolved)}: {sorted(set(unresolved))[:5]}")
    at_patch = {(r["patch"], r["id"]) for r in src["cd"]}
    cid_by_name = by_source["leaguepedia"]
    absent = sum(
        1
        for r in src["lp_players"]
        if core_by[r["game_id"]]["patch"] is not None  # a game without a patch has no snapshot to check
        and (core_by[r["game_id"]]["patch"], cid_by_name[strip_name(r["champion"]) or ""]) not in at_patch
    )
    rep.invariant("every played champion exists in its game's patch snapshot", absent == 0, f"{absent} player rows")

    # ---- teams
    teams = tabs["core_teams"]
    team_keys = {t["team_key"] for t in teams}
    lck_keys = {t["team_key"] for t in teams if t["is_lck"]}
    played_lck = {
        g[f"{side}_team_key"] for g in games if g["is_lck"] for side in ("blue", "red")
    } - {None}
    rep.invariant("LCK team keys equal the teams in linked LCK games", lck_keys == played_lck)
    rep.invariant("every team key in core_games is a core team",
                  all(g[c] is None or g[c] in team_keys for g in games for c in ("blue_team_key", "red_team_key", "winner_team_key")))
    rep.invariant("every game has both team keys", all(g["blue_team_key"] and g["red_team_key"] for g in games if g["oe_game_id"]))
    by_norm: dict[str, set[str]] = defaultdict(set)
    ids_by_source: dict[tuple[str, str], set[str]] = defaultdict(set)
    for r in tabs["core_team_aliases"]:
        if r["alias_kind"] == "name":
            by_norm[norm_key(r["alias"])].add(r["team_key"])
        else:
            ids_by_source[(r["source"], r["alias"])].add(r["team_key"])
    amb_t = sorted(a for a, v in by_norm.items() if len(v) > 1) + sorted(a for (_, a), v in ids_by_source.items() if len(v) > 1)
    rep.invariant("each team alias maps to exactly one team", not amb_t, str(amb_t[:5]))
    rep.invariant("alias team keys exist in core_teams", all(r["team_key"] in team_keys for r in tabs["core_team_aliases"]))

    # ---- GRID <-> Leaguepedia
    if with_grid:
        grid_ids = {g["game_id"]: g for g in src["grid_games"]}
        matched = [g for g in games if g["grid_game_id"]]
        mid = [g["grid_game_id"] for g in matched]
        rep.invariant("GRID games match at most one Leaguepedia game", len(mid) == len(set(mid)) and set(mid) <= set(grid_ids))
        lo, hi = GRID_WINDOW_S
        cand_grid: dict[str, int] = defaultdict(int)
        candidates: dict[str, list[tuple[str, float]]] = defaultdict(list)
        for gg in src["grid_games"]:
            if gg["started_at"] is None:
                continue
            for g in games:
                delta = (g["datetime_utc"] - gg["started_at"]).total_seconds()
                if lo <= delta <= hi:
                    cand_grid[gg["game_id"]] += 1
                    candidates[g["game_id"]].append((gg["game_id"], delta))
        multi = sum(1 for n in cand_grid.values() if n > 1) + sum(len(pairs) > 1 for pairs in candidates.values())
        rep.invariant("GRID time join is 1:1 (no ambiguous candidate in the window)", multi == 0, f"{multi} games with several candidates")
        rep.invariant(
            "GRID links and deltas equal the unambiguous time join",
            multi == 0 and all(
                (candidates.get(g["game_id"]) or [(None, None)]) == [(g["grid_game_id"], g["grid_time_delta_s"])]
                for g in games
            ),
        )
        finished = [g["game_id"] for g in src["grid_games"] if g["finished"]]
        hit = sum(1 for gid in finished if gid in set(mid))
        rate = hit / len(finished) if finished else 0.0
        rep.invariant(f"at least {MIN_MATCH_RATE:.0%} of finished GRID games match", rate >= MIN_MATCH_RATE, f"{hit}/{len(finished)}")
        wrate = sum(1 for g in matched if g["grid_winner_agree"]) / len(matched) if matched else 0.0
        rep.invariant(f"winners agree on at least {MIN_MATCH_RATE:.0%} of matches", wrate >= MIN_MATCH_RATE, f"{wrate:.4f}")
        def picks(rows, source, champion, side):
            by_game = defaultdict(set)
            for r in rows:
                cid = by_source[source].get(strip_name(r[champion]))
                if cid is not None:
                    by_game[r["game_id"]].add((side(r), cid))
            return by_game

        lp_picks = picks(src["lp_players"], "leaguepedia", "champion", lambda r: SIDE_OF_LP.get(r["side"]))
        grid_picks = picks(src["grid_players"], "grid", "character_name", lambda r: r["side"])

        def agrees(g):
            gg = grid_ids.get(g["grid_game_id"])
            if gg is None:
                return False
            leaguepedia_game = lp_by_id.get(g["game_id"])
            winner_side = SIDE_OF_LP.get(leaguepedia_game["winner"]) if leaguepedia_game else None
            winner = gg["winner_team_id"]
            expected_winner = winner_side is not None and winner is not None and winner == gg[f"{winner_side}_team_id"]
            return (
                g["grid_series_id"] == gg["series_id"]
                and g["grid_series_valid"] == gg["series_valid"]
                and g["grid_picks_agree"] == (grid_picks[gg["game_id"]] == lp_picks[g["game_id"]])
                and g["grid_winner_agree"] == expected_winner
            )

        rep.invariant("GRID series and agreement flags reflect source games", all(agrees(g) for g in matched))

    # ---- player crosswalk (in-game handles and source ids only)
    if has_participants:
        part = tabs["core_game_participants"]
        per_game: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for r in part:
            per_game[r["game_id"]].append(r)
        rep.invariant("every game has 10 participants, 5 per side",
                      set(per_game) == set(core_by) and all(len(v) == 10 and sum(x["side"] == "blue" for x in v) == 5 for v in per_game.values()))
        rep.invariant("every participant has an Oracle's Elixir player", all(r["oe_player_id"] for r in part if core_by[r["game_id"]]["oe_game_id"]))
        pairs: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
        for r in part:
            if r["oe_player_id"]:
                pairs["oe_to_lp"][r["oe_player_id"]].add(r["lp_player_handle"])
                pairs["lp_to_oe"][r["lp_player_handle"]].add(r["oe_player_id"])
                if with_grid and r["grid_player_id"]:
                    pairs["oe_to_grid"][r["oe_player_id"]].add(r["grid_player_id"])
                    pairs["grid_to_oe"][r["grid_player_id"]].add(r["oe_player_id"])
        for name, m in pairs.items():
            rep.invariant(f"player crosswalk is one-to-one ({name})", all(len(v) == 1 for v in m.values()), f"{sum(len(v) > 1 for v in m.values())} keys with several")
        bad = parenthesised_names(r[c] for r in part for c in ("lp_player_handle", "oe_player_handle"))
        rep.invariant("no 'Handle (Real Name)' cell in a person_handle column", not bad, f"{len(bad)} cells")

    # ---- DuckDB
    _check_duckdb(rep, ctx, with_grid)

    return rep


_PROBE = (
    "import duckdb,sys;c=duckdb.connect(sys.argv[1],read_only=True);"
    "print(';'.join(f'{t}={n}' for t,n in c.execute('select table_name,row_count from v_row_counts order by 1').fetchall()))"
)


def _check_duckdb(rep: SourceReport, ctx: Context, with_grid: bool) -> None:
    db = ctx.c9_data_dir / DB_NAME
    rep.invariant("c9.duckdb present", db.is_file(), f"{db}: run scripts/build_duckdb.py")
    if not db.is_file():
        return
    root = ctx.c9_data_dir / "processed"
    try:
        r = subprocess.run(
            [sys.executable, "-c", _PROBE, str(db)], cwd=tempfile.gettempdir(), capture_output=True, text=True, timeout=120
        )
    except subprocess.TimeoutExpired:
        rep.invariant("c9.duckdb opens read-only from another working directory", False, "timeout")
        return
    rep.invariant("c9.duckdb opens read-only from another working directory", r.returncode == 0, r.stderr.strip()[-200:])
    if r.returncode != 0:
        return
    got = dict(kv.split("=") for kv in r.stdout.strip().split(";") if kv)
    want = {f.stem: str(pq.read_metadata(f).num_rows) for f in parquet_files(root, with_grid=with_grid)}
    rep.invariant("v_row_counts equals the parquet row counts (database is current)", got == want,
                  f"stale or differing: {sorted(k for k in set(got) | set(want) if got.get(k) != want.get(k))[:5]}")
    import duckdb

    con = duckdb.connect(str(db), read_only=True)
    try:
        sql = [s for (s,) in con.execute("select sql from duckdb_views() where not internal").fetchall()]
        names = {n for (n,) in con.execute("select view_name from duckdb_views() where not internal").fetchall()}
    finally:
        con.close()
    rep.invariant("views use absolute parquet paths", all("read_parquet('/" in s for s in sql if "read_parquet" in s))
    rep.invariant("v_grid_games_clean exists exactly when GRID is built", ("v_grid_games_clean" in names) == with_grid)
