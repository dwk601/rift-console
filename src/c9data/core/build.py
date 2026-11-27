"""Build the core_* crosswalk tables from the processed source tables.

Reads ``processed/<source>/*.parquet`` and writes ``processed/core/*.parquet``. Nothing is fetched.

Join rules (see the plan): Leaguepedia ``game_id`` = gptilt ``game_id``; Leaguepedia
``riot_platform_game_id`` = Oracle's Elixir ``game_id``; GRID joins to Leaguepedia by the nearest start time
within [-90 s, +30 s] (delta = Leaguepedia minus GRID), one-to-one, verified by pick sets and winner.
Team key = Oracle's Elixir team id. Champion id = CommunityDragon id (0 < id < 10000).
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq

from c9data.core import tables as T
from c9data.names import STANDARD_CHAMPION_MAX_ID, ChampionResolver, UnknownChampion, strip_name
from c9data.patch import parse_patch
from c9data.tables import write_table

CORE_DIR = "core"
SOURCE_DIRS = {
    "lp": "leaguepedia",
    "gptilt": "gptilt",
    "oe": "oracles_elixir",
    "grid": "grid",
    "cdragon": "cdragon",
}
GRID_WINDOW_S = (-90.0, 30.0)  # accepted range of (Leaguepedia start - GRID start)
PATCHES_HINT = (
    "fetch the missing patches with `uv run python scripts/fetch_cdragon.py --patches <patch> [<patch> ...]`, "
    "then rebuild"
)
SIDE_OF_LP = {1: "blue", 2: "red"}


class CoreBuildError(RuntimeError):
    pass


@dataclass
class BuildResult:
    counts: dict[str, int] = field(default_factory=dict)
    stats: dict[str, int] = field(default_factory=dict)


Rows = list[dict[str, Any]]


def read_rows(processed: Path, prefix: str, table: str) -> Rows:
    f = processed / SOURCE_DIRS[prefix] / f"{table}.parquet"
    if not f.is_file():
        raise CoreBuildError(f"missing {f}: run the fetch script for {SOURCE_DIRS[prefix]} first")
    return pq.read_table(f).to_pylist()


def side_of_oe(value: str | None) -> str | None:
    return value.lower() if isinstance(value, str) and value.lower() in ("blue", "red") else None


class Champions:
    """Resolves and records every champion name seen, per source."""

    def __init__(self, cdragon_rows: Rows):
        std = [r for r in cdragon_rows if r["is_standard"] and 0 < r["id"] < STANDARD_CHAMPION_MAX_ID]
        std.sort(key=lambda r: (r["patch_major"], r["patch_minor"]), reverse=True)
        self.rows = std
        self.resolver = ChampionResolver(std)
        self.names = {r["name"] for r in std if isinstance(r["name"], str)}
        self.seen: dict[tuple[str, str], tuple[int, str]] = {}
        for r in std:  # CommunityDragon's own names and aliases are aliases too
            for kind, col in (("exact", "name"), ("alias", "alias")):
                v = strip_name(r[col])
                if v:
                    self.seen.setdefault(("cdragon", v), (r["id"], kind))

    def id_of(self, source: str, name: str | None) -> int | None:
        n = strip_name(name)
        if n is None:
            return None
        key = (source, n)
        if key not in self.seen:
            try:
                cid = self.resolver.resolve(n)
            except UnknownChampion as e:
                raise CoreBuildError(f"{source}: champion {n!r} does not resolve to a CommunityDragon champion") from e
            assert cid is not None
            self.seen[key] = (cid, "exact" if n in self.names else "casefold")
        return self.seen[key][0]


def build_core(
    processed: Path,
    *,
    with_grid: bool = True,
    player_crosswalk: bool = True,
    out: Callable[[str], None] = lambda s: None,
) -> BuildResult:
    """Build every core table under ``processed/core``; raises CoreBuildError on any broken join."""
    res = BuildResult()
    lp_games = read_rows(processed, "lp", "lp_games")
    lp_tour = {r["overview_page"]: r for r in read_rows(processed, "lp", "lp_tournaments")}
    lp_players = read_rows(processed, "lp", "lp_game_players")
    lp_draft = read_rows(processed, "lp", "lp_draft_actions")
    gp_games = {r["game_id"]: r for r in read_rows(processed, "gptilt", "gptilt_games")}
    oe_games = {r["game_id"]: r for r in read_rows(processed, "oe", "oe_games")}
    oe_teams = read_rows(processed, "oe", "oe_game_teams")
    oe_players = read_rows(processed, "oe", "oe_game_players")
    cd_champs = read_rows(processed, "cdragon", "cdragon_champions")
    cd_patches: dict[str, str | None] = {}
    for r in cd_champs:
        cd_patches.setdefault(r["patch"], r["source_dir"])
    champs = Champions(cd_champs)

    # ---- patches: every game patch of every source must have a CommunityDragon snapshot
    game_patch: dict[tuple[str, str], str] = {}
    for src, rows in (
        ("leaguepedia", [{"g": g["game_id"], "p": g["patch_canonical"] or g["patch"]} for g in lp_games]),
        ("gptilt", [{"g": g["game_id"], "p": g["patch"]} for g in gp_games.values()]),
        ("oracles_elixir", [{"g": g["game_id"], "p": g["patch"]} for g in oe_games.values()]),
    ):
        for r in rows:
            p = parse_patch(r["p"])
            if p:
                game_patch[(src, r["g"])] = p.canonical
    grid_games: Rows = []
    if with_grid:
        grid_games = read_rows(processed, "grid", "grid_games")
        for g in grid_games:
            p = parse_patch(g["patch"])
            if p:
                game_patch[("grid", g["game_id"])] = p.canonical
    missing = sorted({p for p in game_patch.values() if p not in cd_patches}, key=lambda s: tuple(map(int, s.split("."))))
    if missing:
        raise CoreBuildError(f"games on patches without a CommunityDragon snapshot: {missing}; {PATCHES_HINT}")

    # ---- game keys and teams
    oe_team_of: dict[tuple[str, str], Any] = {}
    for r in oe_teams:
        side = side_of_oe(r["side"])
        if side:
            oe_team_of[(r["game_id"], side)] = r
    league_of = {k: v["league"] for k, v in lp_tour.items()}

    games: Rows = []
    for g in sorted(lp_games, key=lambda r: (r["datetime_utc"], r["game_id"])):
        riot = g["riot_platform_game_id"]
        oe_id = riot if riot in oe_games else None
        blue = oe_team_of.get((oe_id, "blue")) if oe_id else None
        red = oe_team_of.get((oe_id, "red")) if oe_id else None
        winner_side = SIDE_OF_LP.get(g["winner"])
        league = league_of.get(g["overview_page"])
        p = parse_patch(g["patch_canonical"] or g["patch"])
        keys = {"blue": blue["team_id"] if blue else None, "red": red["team_id"] if red else None}
        games.append(
            {
                "game_id": g["game_id"],
                "match_id": g["match_id"],
                "overview_page": g["overview_page"],
                "tournament": g["tournament"],
                "league": league,
                "year": lp_tour[g["overview_page"]]["year"] if g["overview_page"] in lp_tour else None,
                "is_lck": None if league is None else league == "LoL Champions Korea",
                "datetime_utc": g["datetime_utc"],
                "patch": p.canonical if p else None,
                "patch_major": p.major if p else None,
                "patch_minor": p.minor if p else None,
                "n_game_in_match": g["n_game_in_match"],
                "riot_platform_game_id": riot,
                "gptilt_game_id": g["game_id"] if g["game_id"] in gp_games else None,
                "oe_game_id": oe_id,
                "blue_team_key": keys["blue"],
                "red_team_key": keys["red"],
                "winner_team_key": keys.get(winner_side) if winner_side else None,
                "winner_side": winner_side,
                "blue_team_name": g["team1"],
                "red_team_name": g["team2"],
            }
        )
    game_by_id = {g["game_id"]: g for g in games}
    res.stats["games"] = len(games)

    # ---- LP participants by (game, side, champion): needed for GRID pick verification and the crosswalk
    lp_part: dict[tuple[str, str, int], dict[str, Any]] = {}
    for r in lp_players:
        side, cid = SIDE_OF_LP.get(r["side"]), champs.id_of("leaguepedia", r["champion"])
        if side is None or cid is None:
            raise CoreBuildError(f"leaguepedia player row without side or champion: {r['unique_line']!r}")
        k = (r["game_id"], side, cid)
        if k in lp_part:
            raise CoreBuildError(f"duplicate (game, side, champion) in lp_game_players: {k}")
        lp_part[k] = r
    for r in lp_draft:
        champs.id_of("leaguepedia", r["champion"])
    for g in gp_games.values():
        for s in ("blue", "red"):
            for i in range(1, 6):
                champs.id_of("gptilt", g[f"picks_{s}_{i}"])
                champs.id_of("gptilt", g[f"bans_{s}_{i}"])
    oe_part: dict[tuple[str, str, int], dict[str, Any]] = {}
    for r in oe_players:
        side, cid = side_of_oe(r["side"]), champs.id_of("oracles_elixir", r["champion"])
        if side and cid is not None:
            k = (r["game_id"], side, cid)
            if k in oe_part:
                raise CoreBuildError(f"duplicate (game, side, champion) in oe_game_players: {k}")
            oe_part[k] = r
    for r in oe_teams:
        for i in range(1, 6):
            champs.id_of("oracles_elixir", r[f"ban{i}"])
            champs.id_of("oracles_elixir", r[f"pick{i}"])

    # ---- GRID <-> Leaguepedia
    grid_part: dict[tuple[str, str, int], str] = {}
    grid_team_names: dict[tuple[str, str], tuple[str, str]] = {}  # (game, side) -> (team id, name)
    if with_grid:
        grid_players = read_rows(processed, "grid", "grid_game_players")
        grid_teams = read_rows(processed, "grid", "grid_game_teams")
        for r in read_rows(processed, "grid", "grid_draft_actions"):
            champs.id_of("grid", r["character_name"])
        grid_sets: dict[str, set[tuple[str, int]]] = defaultdict(set)
        for r in grid_players:
            cid = champs.id_of("grid", r["character_name"])
            if cid is None:
                continue
            grid_sets[r["game_id"]].add((r["side"], cid))
            grid_part[(r["game_id"], r["side"], cid)] = r["player_id"]
        for r in grid_teams:
            grid_team_names[(r["game_id"], r["side"])] = (r["team_id"], strip_name(r["team_name"]) or "")
        match_stats = _match_grid(games, grid_games, grid_sets, lp_part, res)
        for g in games:
            g.update(match_stats.get(g["game_id"], {}))
    for g in games:
        for c in ("grid_game_id", "grid_series_id", "grid_series_valid", "grid_picks_agree", "grid_winner_agree", "grid_time_delta_s"):
            g.setdefault(c, None)

    # ---- teams
    aliases: dict[tuple[str, str, str], set[str]] = defaultdict(set)
    alias_games: dict[tuple[str, str, str], set[str]] = defaultdict(set)

    def alias(source: str, kind: str, name: str | None, key: str | None, game_id: str) -> None:
        n = strip_name(name) if name else None
        if n and key:
            aliases[(source, kind, n)].add(key)
            alias_games[(source, kind, n)].add(game_id)

    for g in games:
        for side in ("blue", "red"):
            key = g[f"{side}_team_key"]
            alias("leaguepedia", "name", g[f"{side}_team_name"], key, g["game_id"])
            gpg = gp_games.get(g["game_id"])
            if gpg:
                alias("gptilt", "name", gpg[f"team_{side}"], key, g["game_id"])
            if g["oe_game_id"]:
                alias("oracles_elixir", "name", oe_team_of[(g["oe_game_id"], side)]["team_name"], key, g["game_id"])
            if g["grid_game_id"] and g["grid_picks_agree"] and g["grid_winner_agree"]:
                tid, tname = grid_team_names.get((g["grid_game_id"], side), (None, None))
                alias("grid", "id", tid, key, g["game_id"])
                alias("grid", "name", tname, key, g["game_id"])
    conflicts = {k: v for k, v in aliases.items() if len(v) > 1}
    if conflicts:
        raise CoreBuildError(f"team aliases mapping to several team keys: {sorted(conflicts)[:5]}")
    team_alias_rows = [
        {"source": s, "alias_kind": k, "alias": a, "team_key": next(iter(v)), "n_games": len(alias_games[(s, k, a)])}
        for (s, k, a), v in sorted(aliases.items())
    ]
    team_rows = _team_rows(games, oe_team_of)

    # ---- champions
    champ_rows = _champion_rows(champs)
    champ_alias_rows = [
        {"source": s, "alias": a, "champion_id": cid, "match_kind": kind}
        for (s, a), (cid, kind) in sorted(champs.seen.items())
    ]

    # ---- patches
    patch_rows = _patch_rows(games, cd_patches)

    tables: dict[str, Rows] = {
        "core_games": games,
        "core_teams": team_rows,
        "core_team_aliases": team_alias_rows,
        "core_champions": champ_rows,
        "core_champion_aliases": champ_alias_rows,
        "core_patches": patch_rows,
    }
    if player_crosswalk:
        tables["core_game_participants"] = _participants(games, lp_part, oe_part, grid_part, with_grid)

    out_dir = processed / CORE_DIR
    wanted = {s.name: s for s in T.specs_for(with_grid=with_grid, player_crosswalk=player_crosswalk)}
    out_dir.mkdir(parents=True, exist_ok=True)
    for stale in out_dir.glob("core_*.parquet"):
        if stale.stem not in wanted:
            stale.unlink()
    for name, spec in wanted.items():
        rows = [{c: r.get(c) for c in spec.column_names} for r in tables[name]]
        write_table(spec, rows, out_dir)
        res.counts[name] = len(rows)
        out(f"{name}: {len(rows)} rows")
    return res


def _match_grid(
    games: Rows,
    grid_games: Rows,
    grid_sets: dict[str, set[tuple[str, int]]],
    lp_part: dict[tuple[str, str, int], Any],
    res: BuildResult,
) -> dict[str, dict[str, Any]]:
    """Nearest-start-time one-to-one match; returns core_games grid_* columns keyed by Leaguepedia game id."""
    lo, hi = GRID_WINDOW_S
    lp_sets: dict[str, set[tuple[str, int]]] = defaultdict(set)
    for (gid, side, cid) in lp_part:
        lp_sets[gid].add((side, cid))
    cands: list[tuple[float, str, str, float]] = []
    per_grid: dict[str, int] = defaultdict(int)
    per_lp: dict[str, int] = defaultdict(int)
    for gg in grid_games:
        if gg["started_at"] is None:
            continue
        for g in games:
            delta = (g["datetime_utc"] - gg["started_at"]).total_seconds()
            if lo <= delta <= hi:
                cands.append((abs(delta), gg["game_id"], g["game_id"], delta))
                per_grid[gg["game_id"]] += 1
                per_lp[g["game_id"]] += 1
    cands.sort()
    used_grid: set[str] = set()
    used_lp: set[str] = set()
    pairs: dict[str, tuple[Any, float]] = {}
    gg_by_id = {g["game_id"]: g for g in grid_games}
    core_by_id = {g["game_id"]: g for g in games}
    for _, gid, lid, delta in cands:
        if gid in used_grid or lid in used_lp:
            continue
        used_grid.add(gid)
        used_lp.add(lid)
        pairs[lid] = (gg_by_id[gid], delta)
    res.stats["grid_matched"] = len(pairs)
    res.stats["grid_games_with_several_candidates"] = sum(1 for n in per_grid.values() if n > 1)
    res.stats["lp_games_with_several_candidates"] = sum(1 for n in per_lp.values() if n > 1)
    res.stats["grid_candidate_pairs_dropped"] = len(cands) - len(pairs)
    out: dict[str, dict[str, Any]] = {}
    for lid, (gg, delta) in pairs.items():
        core = core_by_id[lid]
        gw = gg["winner_team_id"]
        gside = "blue" if gw is not None and gw == gg["blue_team_id"] else "red" if gw is not None and gw == gg["red_team_id"] else None
        out[lid] = {
            "grid_game_id": gg["game_id"],
            "grid_series_id": gg["series_id"],
            "grid_series_valid": gg["series_valid"],
            "grid_picks_agree": grid_sets.get(gg["game_id"], set()) == lp_sets.get(lid, set()),
            "grid_winner_agree": gside is not None and gside == core["winner_side"],
            "grid_time_delta_s": delta,
        }
    return out


def _team_rows(games: Rows, oe_team_of: dict[tuple[str, str], Any]) -> Rows:
    info: dict[str, dict[str, Any]] = {}
    for g in sorted(games, key=lambda r: (r["datetime_utc"], r["game_id"])):
        for side in ("blue", "red"):
            key = g[f"{side}_team_key"]
            if not key:
                continue
            t = info.setdefault(key, {"team_key": key, "is_lck": False, "n_games": 0, "first_game_utc": g["datetime_utc"]})
            t["team_name"] = strip_name(oe_team_of[(g["oe_game_id"], side)]["team_name"])
            t["is_lck"] = t["is_lck"] or bool(g["is_lck"])
            t["n_games"] += 1
            t["last_game_utc"] = g["datetime_utc"]
    return sorted(info.values(), key=lambda r: r["team_key"])


def _champion_rows(champs: Champions) -> Rows:
    first: dict[int, dict[str, Any]] = {}
    for r in champs.rows:  # latest patch first
        first.setdefault(r["id"], {"champion_id": r["id"], "name": r["name"], "alias": r["alias"], "latest_patch": r["patch"]})
    return sorted(first.values(), key=lambda r: r["champion_id"])


def _patch_rows(games: Rows, cd_patches: dict[str, str | None]) -> Rows:
    rows: dict[str, dict[str, Any]] = {}
    for p, src in cd_patches.items():
        parsed = parse_patch(p)
        assert parsed
        rows[p] = {"patch": p, "patch_major": parsed.major, "patch_minor": parsed.minor, "cdragon_source_dir": src, "n_games": 0}
    for g in sorted(games, key=lambda r: (r["datetime_utc"], r["game_id"])):
        if g["patch"] is None:  # an empty patch is NULL and belongs to no core_patches row
            continue
        r = rows[g["patch"]]
        r["n_games"] += 1
        r.setdefault("first_game_utc", g["datetime_utc"])
        r["last_game_utc"] = g["datetime_utc"]
    return sorted(rows.values(), key=lambda r: (r["patch_major"], r["patch_minor"]))


def _participants(
    games: Rows,
    lp_part: dict[tuple[str, str, int], dict[str, Any]],
    oe_part: dict[tuple[str, str, int], dict[str, Any]],
    grid_part: dict[tuple[str, str, int], str],
    with_grid: bool,
) -> Rows:
    by_id = {g["game_id"]: g for g in games}
    rows: Rows = []
    for (gid, side, cid), lp in sorted(lp_part.items()):
        g = by_id[gid]
        oe = oe_part.get((g["oe_game_id"], side, cid)) if g["oe_game_id"] else None
        row = {
            "game_id": gid,
            "side": side,
            "champion_id": cid,
            "team_key": g[f"{side}_team_key"],
            "role": lp["role"],
            "lp_unique_line": lp["unique_line"],
            "lp_player_handle": strip_name(lp["name"]),
            "oe_player_id": oe["player_id"] if oe else None,
            "oe_player_handle": strip_name(oe["player_handle"]) if oe else None,
        }
        if with_grid:
            row["grid_player_id"] = grid_part.get((g["grid_game_id"], side, cid)) if g["grid_game_id"] else None
        rows.append(row)
    return rows
