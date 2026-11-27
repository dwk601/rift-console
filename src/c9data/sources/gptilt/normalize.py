"""Scope filtering and type casting for the gptilt tables. Pure functions over row dicts."""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from c9data.names import norm_key, strip_name
from c9data.patch import parse_patch
from c9data.sources.gptilt.tables import (
    INTERNATIONAL_LEAGUES,
    INTERNATIONAL_REGION,
    LCK_LEAGUE,
    PICK_BAN_SLOTS,
    RAW_COLUMNS,
    SCOPE_YEARS,
    SIDES,
)

Row = Mapping[str, Any]


class NormalizeError(ValueError):
    pass


def _text(v: Any) -> str | None:
    if v is None:
        return None
    s = str(v).strip()
    return s or None


def _int(v: Any) -> int | None:
    s = _text(v)
    if s is None:
        return None
    try:
        return int(s)
    except ValueError as e:
        raise NormalizeError(f"not an integer: {v!r}") from e


def _date(v: Any) -> dt.date | None:
    s = _text(v)
    return None if s is None else dt.date.fromisoformat(s)


def _timestamp(v: Any) -> dt.datetime | None:
    s = _text(v)
    return None if s is None else dt.datetime.fromisoformat(s).replace(tzinfo=dt.UTC)


def parse_gamelength(v: Any) -> int | None:
    """'MM:SS' or 'H:MM:SS' to seconds."""
    s = _text(v)
    if s is None:
        return None
    parts = s.split(":")
    if not 2 <= len(parts) <= 3 or not all(p.isdigit() for p in parts):
        raise NormalizeError(f"unknown game length shape: {v!r}")
    secs = 0
    for p in parts:
        secs = secs * 60 + int(p)
    return secs


def check_columns(kind: str, rows: Sequence[Row]) -> None:
    """Raw schema drift fails loudly."""
    if rows and set(rows[0]) != set(RAW_COLUMNS[kind]):
        raise NormalizeError(f"raw {kind} columns changed: {sorted(rows[0])}")


def in_scope_tournament(t: Row) -> bool:
    if t["year"] not in SCOPE_YEARS:
        return False
    if t["league"] == LCK_LEAGUE:
        return True
    return t["league"] in INTERNATIONAL_LEAGUES and t["region"] == INTERNATIONAL_REGION


@dataclass
class Result:
    tournaments: list[dict[str, Any]]
    matches: list[dict[str, Any]]
    games: list[dict[str, Any]]
    stats: dict[str, int] = field(default_factory=dict)


def lck_team_keys(
    tournaments: Mapping[str, Row], matches: Iterable[Row], games: Iterable[Row]
) -> dict[str, set[str]]:
    """Per year: casefolded alphanumeric names of teams seen in that year's LCK tournaments."""
    teams: dict[str, set[str]] = {y: set() for y in SCOPE_YEARS}
    for t, a, b in (
        *((g["tournament"], g["team_blue"], g["team_red"]) for g in games),
        *((m["tournament"], m["team1"], m["team2"]) for m in matches),
    ):
        tr = tournaments.get(t)
        if tr is not None and tr["league"] == LCK_LEAGUE:
            teams[tr["year"]].update(k for k in (norm_key(a), norm_key(b)) if k)
    return teams


def _pick_ban_cells(g: Row) -> dict[str, str | None]:
    out: dict[str, str | None] = {}
    for kind in ("picks", "bans"):
        for side in SIDES:
            items = list(g[f"{kind}_{side}"] or [])
            if len(items) != PICK_BAN_SLOTS:
                raise NormalizeError(f"game {g['game_id']}: {len(items)} {kind}_{side} entries")
            for i, name in enumerate(items, 1):
                out[f"{kind}_{side}_{i}"] = strip_name(name)
    return out


def normalize(
    raw_tournaments: Sequence[Row], raw_matches: Sequence[Row], raw_games: Sequence[Row]
) -> Result:
    for kind, rows in (("tournaments", raw_tournaments), ("matches", raw_matches), ("games", raw_games)):
        check_columns(kind, rows)
    scope = {t["tournament_id"]: t for t in raw_tournaments if in_scope_tournament(t)}
    scope_matches = [m for m in raw_matches if m["tournament"] in scope]
    scope_games = [g for g in raw_games if g["tournament"] in scope]
    lck = lck_team_keys(scope, scope_matches, scope_games)

    def keep(tid: str, a: str, b: str) -> bool:
        t = scope[tid]
        return t["league"] == LCK_LEAGUE or bool({norm_key(a), norm_key(b)} & lck[t["year"]])

    kept_matches = [m for m in scope_matches if keep(m["tournament"], m["team1"], m["team2"])]
    kept_games = [g for g in scope_games if keep(g["tournament"], g["team_blue"], g["team_red"])]

    tournaments = [
        {
            "tournament_id": t["tournament_id"].strip(),
            "name": _text(t["name"]),
            "league": _text(t["league"]),
            "region": _text(t["region"]),
            "split": _text(t["split"]),
            "year": _int(t["year"]),
            "tier": _text(t["tier"]),
            "date_start": _date(t["date_start"]),
            "date_end": _date(t["date_end"]),
            "source_url": _text(t["source_url"]),
        }
        for t in scope.values()
    ]
    matches = [
        {
            "match_id": m["match_id"].strip(),
            "tournament": m["tournament"].strip(),
            "tab": _text(m["tab"]),
            "team1": _text(m["team1"]),
            "team2": _text(m["team2"]),
            "team1_score": _int(m["team1_score"]),
            "team2_score": _int(m["team2_score"]),
            "winner": _int(m["winner"]),
            "best_of": _int(m["best_of"]),
            "datetime_utc": _timestamp(m["datetime_utc"]),
            "source_url": _text(m["source_url"]),
        }
        for m in kept_matches
    ]
    games = []
    for g in kept_games:
        parse_patch(g["patch"])  # unknown shapes raise
        games.append(
            {
                "game_id": g["game_id"].strip(),
                "match_id": g["match_id"].strip(),
                "tournament": g["tournament"].strip(),
                "game_number": _int(g["game_number"]),
                "datetime_utc": _timestamp(g["datetime_utc"]),
                "patch": _text(g["patch"]),
                "team_blue": _text(g["team_blue"]),
                "team_red": _text(g["team_red"]),
                "winner": _text(g["winner"]),
                **_pick_ban_cells(g),
                "gamelength_seconds": parse_gamelength(g["gamelength"]),
                "riot_game_id": _text(g["riot_game_id"]),
                "vod": _text(g["vod"]),
                "source_url": _text(g["source_url"]),
            }
        )
    stats = {
        "raw_tournaments": len(raw_tournaments),
        "raw_matches": len(raw_matches),
        "raw_games": len(raw_games),
        "scope_tournaments": len(scope),
        "scope_matches_before_team_filter": len(scope_matches),
        "scope_games_before_team_filter": len(scope_games),
        "scope_matches": len(matches),
        "scope_games": len(games),
    }
    return Result(tournaments, matches, games, stats)
