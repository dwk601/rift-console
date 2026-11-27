"""Concatenate, dedupe, scope-filter and split the raw rows into the three oe_* tables."""

from __future__ import annotations

import csv
import datetime as dt
import hashlib
from collections import defaultdict
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from c9data.patch import parse_patch
from c9data.sources.oracles_elixir.tables import (
    INTERNATIONAL,
    PLAYER_FIELDS,
    PLAYER_PARTICIPANTS,
    TEAM_FIELDS,
    TEAM_PARTICIPANTS,
    YEARS,
    Field,
)

csv.field_size_limit(1 << 24)
REQUIRED = ("gameid", "participantid", "league", "year", "teamid", "playerid", "side", "position", "teamname", "result")
GAME_LEVEL_SAME = ("league", "year", "split", "playoffs", "date", "game", "patch", "datacompleteness")
ROWS_PER_GAME = len(PLAYER_PARTICIPANTS) + len(TEAM_PARTICIPANTS)


class NormalizeError(ValueError):
    pass


Row = dict[str, str]


@dataclass
class Stats:
    raw_rows: int = 0
    duplicate_keys: int = 0  # keys seen more than once
    duplicate_conflicts: int = 0  # repeated rows that differ from the first copy
    candidate_rows: int = 0
    games: int = 0
    lck_team_ids: int = 0
    games_by_league: dict[str, int] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return dict(self.__dict__)


def _clean(v: str | None) -> str | None:
    if v is None:
        return None
    v = v.strip()
    return v if v and v.lower() not in ("nan", "none") else None


def read_rows(path: Path) -> Iterator[Row]:
    with path.open(newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        missing = [c for c in REQUIRED if c not in (reader.fieldnames or [])]
        if missing:
            raise NormalizeError(f"{path.name}: missing columns {missing}")
        yield from reader


def _digest(row: Mapping[str, str]) -> bytes:
    return hashlib.md5("\x1f".join(f"{k}={row[k]}" for k in sorted(row)).encode()).digest()


def _is_candidate(row: Mapping[str, str]) -> bool:
    return row["league"] in ("LCK", *INTERNATIONAL) and row["year"].strip() in {str(y) for y in YEARS}


def dedupe(sources: Iterable[tuple[int, Iterable[Row]]]) -> tuple[list[tuple[int, Row]], Stats]:
    """Concatenate files in order; drop repeats of (gameid, participantid); keep scope-league candidates.

    A repeat is compared with the first copy on the full row; a differing repeat is a conflict.
    """
    stats = Stats()
    seen: dict[tuple[str, str], bytes] = {}
    dup_keys: set[tuple[str, str]] = set()
    kept: list[tuple[int, Row]] = []
    for file_year, rows in sources:
        for row in rows:
            stats.raw_rows += 1
            key = (row["gameid"], row["participantid"])
            d = _digest(row)
            if key in seen:
                if key not in dup_keys:
                    dup_keys.add(key)
                    stats.duplicate_keys += 1
                if seen[key] != d:
                    stats.duplicate_conflicts += 1
                continue
            seen[key] = d
            if _is_candidate(row):
                kept.append((file_year, row))
    stats.candidate_rows = len(kept)
    return kept, stats


def select_scope(candidates: Sequence[tuple[int, Row]], stats: Stats) -> dict[str, list[tuple[int, Row]]]:
    """Games of year in YEARS with league LCK, or an international league with at least one LCK teamid."""
    lck_ids = {r["teamid"] for _, r in candidates if r["league"] == "LCK" and r["teamid"].strip()}
    stats.lck_team_ids = len(lck_ids)
    by_game: dict[str, list[tuple[int, Row]]] = defaultdict(list)
    for fy, r in candidates:
        by_game[r["gameid"]].append((fy, r))
    scoped: dict[str, list[tuple[int, Row]]] = {}
    for gid, rows in by_game.items():
        leagues = {r["league"] for _, r in rows}
        if len(leagues) != 1:
            raise NormalizeError(f"game {gid}: rows span leagues {sorted(leagues)}")
        if "LCK" in leagues or any(r["teamid"] in lck_ids for _, r in rows):
            scoped[gid] = rows
    return scoped


def parse_value(raw: str | None, dtype: str, col: str) -> Any:
    v = _clean(raw)
    if v is None:
        return None
    try:
        if dtype == "string":
            return v
        x = float(v)
        if dtype == "float":
            return x
        if dtype == "int":
            if x != int(x):
                raise ValueError("not integral")
            return int(x)
        if dtype == "bool":
            if x not in (0.0, 1.0):
                raise ValueError("not 0/1")
            return bool(int(x))
    except (ValueError, OverflowError) as e:
        raise NormalizeError(f"column {col}: bad {dtype} value {v!r} ({e})") from None
    raise AssertionError(dtype)


def _fields(row: Mapping[str, str], fields: Sequence[Field]) -> dict[str, Any]:
    # a column absent from a yearly file's header reads as NULL
    return {f.name: parse_value(row.get(f.raw), f.dtype, f.raw) for f in fields}


def _require(row: Mapping[str, str], col: str, gid: str) -> str:
    v = _clean(row.get(col))
    if v is None:
        raise NormalizeError(f"game {gid}: null {col}")
    return v


def build_game(gid: str, rows: Sequence[tuple[int, Row]]) -> tuple[dict, list[dict], list[dict]]:
    by_pid: dict[int, tuple[int, Row]] = {}
    for fy, r in rows:
        pid = int(r["participantid"])
        if pid in by_pid:
            raise NormalizeError(f"game {gid}: participantid {pid} repeated")
        by_pid[pid] = (fy, r)
    expected = set(PLAYER_PARTICIPANTS) | set(TEAM_PARTICIPANTS)
    if len(rows) != ROWS_PER_GAME or set(by_pid) != expected:
        raise NormalizeError(f"game {gid}: {len(rows)} rows, participants {sorted(by_pid)}; expected {ROWS_PER_GAME}")
    for col in GAME_LEVEL_SAME:
        if len({_clean(r.get(col)) for _, r in rows}) != 1:
            raise NormalizeError(f"game {gid}: column {col} differs between rows")
    first_fy, head = by_pid[100]

    teams = []
    for pid, side in TEAM_PARTICIPANTS.items():
        _, r = by_pid[pid]
        if r["side"] != side:
            raise NormalizeError(f"game {gid}: participant {pid} side {r['side']!r}")
        team: dict[str, Any] = {
            "game_id": gid,
            "side": side,
            "team_id": _require(r, "teamid", gid),
            "team_name": _require(r, "teamname", gid),
            "win": parse_value(r["result"], "bool", "result"),
        }
        if team["win"] is None:
            raise NormalizeError(f"game {gid}: null result")
        for k in ("ban", "pick"):
            for i in range(1, 6):
                team[f"{k}{i}"] = _clean(r.get(f"{k}{i}"))
        team.update(_fields(r, TEAM_FIELDS))
        teams.append(team)
    blue, red = teams
    if blue["win"] == red["win"]:
        raise NormalizeError(f"game {gid}: results do not name exactly one winner")
    winner = blue if blue["win"] else red

    players = []
    for pid in PLAYER_PARTICIPANTS:
        _, r = by_pid[pid]
        side = "Blue" if pid <= 5 else "Red"
        if r["side"] != side:
            raise NormalizeError(f"game {gid}: participant {pid} side {r['side']!r}")
        team = blue if side == "Blue" else red
        if _require(r, "teamid", gid) != team["team_id"]:
            raise NormalizeError(f"game {gid}: participant {pid} team differs from its team row")
        p: dict[str, Any] = {
            "game_id": gid,
            "participant_id": pid,
            "side": side,
            "position": _require(r, "position", gid),
            "player_id": _require(r, "playerid", gid),
            "player_handle": _require(r, "playername", gid),
            "team_id": team["team_id"],
            "team_name": team["team_name"],
            "champion": _require(r, "champion", gid),
            "win": team["win"],
        }
        p.update(_fields(r, PLAYER_FIELDS))
        players.append(p)

    patch = parse_patch(head.get("patch"))
    try:
        when = dt.datetime.strptime(_require(head, "date", gid), "%Y-%m-%d %H:%M:%S").replace(tzinfo=dt.UTC)
    except ValueError as e:
        raise NormalizeError(f"game {gid}: bad date ({e})") from None
    game = {
        "game_id": gid,
        "league": _require(head, "league", gid),
        "year": int(_require(head, "year", gid)),
        "split": _clean(head.get("split")),
        "playoffs": parse_value(head.get("playoffs"), "bool", "playoffs"),
        "game_date": when,
        "game_number": parse_value(head.get("game"), "int", "game"),
        "patch_raw": _clean(head.get("patch")),
        "patch": patch.canonical if patch else None,
        "patch_major": patch.major if patch else None,
        "patch_minor": patch.minor if patch else None,
        "data_complete": _require(head, "datacompleteness", gid) == "complete",
        "game_length_s": parse_value(head.get("gamelength"), "int", "gamelength"),
        "blue_team_id": blue["team_id"],
        "red_team_id": red["team_id"],
        "winner_team_id": winner["team_id"],
        "winner_side": winner["side"],
        "source_file_year": first_fy,
    }
    for k in ("playoffs", "game_number", "game_length_s"):
        if game[k] is None:
            raise NormalizeError(f"game {gid}: null {k}")
    return game, teams, players


def normalize(sources: Iterable[tuple[int, Iterable[Row]]]) -> tuple[dict[str, list[dict]], Stats]:
    candidates, stats = dedupe(sources)
    if stats.duplicate_conflicts:
        raise NormalizeError(f"{stats.duplicate_conflicts} repeated (gameid, participantid) rows differ between copies")
    scoped = select_scope(candidates, stats)
    games: list[dict] = []
    teams: list[dict] = []
    players: list[dict] = []
    for gid in sorted(scoped):
        g, t, p = build_game(gid, scoped[gid])
        games.append(g)
        teams += t
        players += p
    stats.games = len(games)
    by_league: dict[str, int] = defaultdict(int)
    for g in games:
        by_league[g["league"]] += 1
    stats.games_by_league = dict(sorted(by_league.items()))
    if not stats.lck_team_ids:
        raise NormalizeError("no LCK team ids in the selected scope")
    return {"oe_games": games, "oe_game_teams": teams, "oe_game_players": players}, stats
