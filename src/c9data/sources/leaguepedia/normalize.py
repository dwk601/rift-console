"""Normalize raw Cargo rows into the lp_* tables, applying the LCK-team filter."""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from c9data.names import norm_key, strip_name
from c9data.patch import parse_patch
from c9data.sources.leaguepedia import fields as F
from c9data.sources.leaguepedia import tables as T

Row = dict[str, Any]


def to_str(v: Any) -> str | None:
    if v is None:
        return None
    s = str(v).strip()
    return s or None


def to_int(v: Any) -> int | None:
    s = to_str(v)
    if s is None:
        return None
    try:
        return int(s)
    except ValueError:
        f = float(s)
        if f != int(f):
            raise ValueError(f"not an integer: {v!r}") from None
        return int(f)


def to_float(v: Any) -> float | None:
    s = to_str(v)
    return None if s is None else float(s)


_TRUE = {"1", "yes", "true"}
_FALSE = {"0", "no", "false"}


def to_bool(v: Any) -> bool | None:
    s = to_str(v)
    if s is None:
        return None
    k = s.casefold()
    if k in _TRUE:
        return True
    if k in _FALSE:
        return False
    raise ValueError(f"not a boolean: {v!r}")


def to_ts(v: Any) -> dt.datetime | None:
    s = to_str(v)
    if s is None:
        return None
    return dt.datetime.fromisoformat(s.replace(" ", "T")).replace(tzinfo=dt.UTC)


def to_date(v: Any) -> dt.date | None:
    s = to_str(v)
    return None if s is None else dt.date.fromisoformat(s[:10])


def to_champion(v: Any) -> str | None:
    return strip_name(to_str(v))


_CONVERTERS: dict[str, Callable[[Any], Any]] = {
    "string": to_str,
    "int": to_int,
    "float": to_float,
    "bool": to_bool,
    "timestamp": to_ts,
    "date": to_date,
}


def _convert(spec_cols: Sequence[Any], raw: Mapping[str, Any], skip: set[str] = frozenset()) -> Row:
    out: Row = {}
    for c in spec_cols:
        if c.name in skip:
            continue
        conv = to_champion if c.name == "champion" else _CONVERTERS[c.dtype]
        out[c.name] = conv(raw.get(c.name))
    return out


def _with_patch(row: Row, raw_patch: Any) -> None:
    p = parse_patch(raw_patch)
    row["patch_canonical"] = p.canonical if p else None
    row["patch_major"] = p.major if p else None
    row["patch_minor"] = p.minor if p else None


def _pick_set(row: Mapping[str, Any], n: int) -> frozenset[str]:
    names = [to_champion(row.get(f"team{n}_pick{i}")) for i in range(1, 6)]
    return frozenset(x.casefold() for x in names if x)


def _listed_set(value: Any) -> frozenset[str]:
    return frozenset(x.strip().casefold() for x in (to_str(value) or "").split(",") if x.strip())


def pick_ban_sides(pb: Mapping[str, Any], sg: Mapping[str, Any]) -> dict[int, int]:
    """Map the pick/ban table's team order (1, 2) to the scoreboard side (1 = blue, 2 = red).

    The pick/ban table's Team1/Team2 is not always the scoreboard's Team1/Team2. Match on team name
    (casefolded, alphanumeric only) first; when names are absent or contradict, use the pick set.
    """
    pb1, pb2 = norm_key(pb.get("team1")), norm_key(pb.get("team2"))
    sg1, sg2 = norm_key(sg.get("team1")), norm_key(sg.get("team2"))
    same = bool(pb1 and pb1 == sg1) or bool(pb2 and pb2 == sg2)
    swap = bool(pb1 and pb1 == sg2) or bool(pb2 and pb2 == sg1)
    if same != swap:
        return {1: 2, 2: 1} if swap else {1: 1, 2: 2}
    p1, p2 = _pick_set(pb, 1), _pick_set(pb, 2)
    s1, s2 = _listed_set(sg.get("team1_picks")), _listed_set(sg.get("team2_picks"))
    same = bool(p1) and p1 == s1 or bool(p2) and p2 == s2
    swap = bool(p1) and p1 == s2 or bool(p2) and p2 == s1
    if same != swap:
        return {1: 2, 2: 1} if swap else {1: 1, 2: 2}
    raise ValueError(f"cannot map pick/ban teams to scoreboard sides for game {sg.get('game_id')!r}")


@dataclass
class Normalized:
    tournaments: list[Row]
    matches: list[Row]
    games: list[Row]
    players: list[Row]
    draft: list[Row]
    orphan_pick_bans: list[str]
    lck_teams: dict[int, list[str]] = field(default_factory=dict)
    dropped: dict[str, int] = field(default_factory=dict)


def lck_team_keys(tournaments: list[Row], raw_games: list[Row]) -> dict[int, set[str]]:
    """Casefolded alphanumeric team names seen in LCK tournaments, per year."""
    league = {t["overview_page"]: (t["year"], t["league"]) for t in tournaments}
    out: dict[int, set[str]] = {}
    for g in raw_games:
        year, lg = league.get(g["overview_page"], (None, None))
        if lg != F.LCK_LEAGUE or year is None:
            continue
        s = out.setdefault(year, set())
        for side in ("team1", "team2"):
            k = norm_key(g.get(side))
            if k:
                s.add(k)
    return out


def normalize(raw: Mapping[str, list[Row]]) -> Normalized:
    tournaments = [_convert(T.TOURNAMENTS.columns, r) for r in raw["tournaments"]]
    year_of = {t["overview_page"]: t["year"] for t in tournaments}
    raw_games = list(raw["games"])
    # the filter needs the year as an int and the raw team names
    tmp_t = [{"overview_page": t["overview_page"], "year": t["year"], "league": t["league"]} for t in tournaments]
    lck = lck_team_keys(tmp_t, raw_games)

    def in_scope(r: Mapping[str, Any]) -> bool:
        teams = lck.get(year_of.get(r["overview_page"]), set())
        return norm_key(r.get("team1")) in teams or norm_key(r.get("team2")) in teams

    matches = []
    for r in raw["matches"]:
        if not in_scope(r):
            continue
        row = _convert(T.MATCHES.columns, r, skip={"patch_canonical", "patch_major", "patch_minor"})
        _with_patch(row, r.get("patch"))
        matches.append(row)

    games = []
    for r in raw_games:
        if not in_scope(r):
            continue
        row = _convert(T.GAMES.columns, r, skip={"patch_canonical", "patch_major", "patch_minor"})
        _with_patch(row, r.get("patch"))
        games.append(row)
    game_ids = {g["game_id"] for g in games}
    raw_game_ids = {to_str(g["game_id"]) for g in raw_games}

    players = [_convert(T.GAME_PLAYERS.columns, r) for r in raw["players"] if to_str(r["game_id"]) in game_ids]

    draft: list[Row] = []
    orphans: list[str] = []
    sg_by_id = {to_str(g["game_id"]): g for g in raw_games}
    for r in raw["picks_bans"]:
        gid = to_str(r["game_id"])
        if gid not in sg_by_id:
            orphans.append(to_str(r["unique_line"]) or "")
            continue
        if gid not in game_ids:
            continue
        sides = pick_ban_sides(r, sg_by_id[gid])
        base = {
            "game_id": gid,
            "match_id": to_str(r.get("match_id")),
            "overview_page": to_str(r.get("overview_page")),
            "is_complete": to_bool(r.get("is_complete")),
            "pb_unique_line": to_str(r.get("unique_line")),
        }
        for n in (1, 2):
            side = sides[n]
            team = to_str(sg_by_id[gid].get(f"team{side}"))
            common = {**base, "pb_team_number": n, "side": side, "team": team}
            for slot in range(1, 6):
                draft.append(
                    {**common, "action": "ban", "slot": slot,
                     "champion": to_champion(r.get(f"team{n}_ban{slot}")), "role": None}
                )
            for slot in range(1, 6):
                draft.append(
                    {**common, "action": "pick", "slot": slot,
                     "champion": to_champion(r.get(f"team{n}_pick{slot}")), "role": to_str(r.get(f"team{n}_role{slot}"))}
                )
    return Normalized(
        tournaments=tournaments,
        matches=matches,
        games=games,
        players=players,
        draft=draft,
        orphan_pick_bans=sorted(orphans),
        lck_teams={y: sorted(s) for y, s in lck.items()},
        dropped={
            "matches": len(raw["matches"]) - len(matches),
            "games": len(raw_games) - len(games),
            "players": len(raw["players"]) - len(players),
        },
    )
