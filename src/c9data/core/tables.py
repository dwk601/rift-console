"""TableSpecs for the core_* crosswalk tables.

Columns whose name matches the GRID filter in ``validate.py`` (a ``grid`` word) exist only in builds
that include GRID; ``specs_for(with_grid=False)`` drops them (and the tables built only from GRID).
"""

from __future__ import annotations

import re

from c9data.tables import Column as C
from c9data.tables import TableSpec

GRID_WORD_RE = re.compile(r"(^|_)grid(_|$)", re.IGNORECASE)

GAMES = TableSpec(
    "core_games",
    (
        C("game_id", "string", "id", nullable=False),
        C("match_id", "string", "id"),
        C("overview_page", "string", "id"),
        C("tournament", "string", "text"),
        C("league", "string", "text"),
        C("year", "int", "number"),
        C("is_lck", "bool", "flag"),
        C("datetime_utc", "timestamp", "time"),
        C("patch", "string", "patch"),
        C("patch_major", "int", "number"),
        C("patch_minor", "int", "number"),
        C("n_game_in_match", "int", "number"),
        C("riot_platform_game_id", "string", "id"),
        C("gptilt_game_id", "string", "id"),
        C("oe_game_id", "string", "id"),
        C("blue_team_key", "string", "id"),
        C("red_team_key", "string", "id"),
        C("winner_team_key", "string", "id"),
        C("winner_side", "string", "text"),
        C("blue_team_name", "string", "team_name"),
        C("red_team_name", "string", "team_name"),
        C("grid_game_id", "string", "id"),
        C("grid_series_id", "string", "id"),
        C("grid_series_valid", "bool", "flag"),
        C("grid_picks_agree", "bool", "flag"),
        C("grid_winner_agree", "bool", "flag"),
        C("grid_time_delta_s", "float", "number"),
    ),
    ("game_id",),
    "One row per Leaguepedia game in scope, with the ids it carries in gptilt, Oracle's Elixir and GRID.",
)

TEAMS = TableSpec(
    "core_teams",
    (
        C("team_key", "string", "id", nullable=False),
        C("team_name", "string", "team_name"),
        C("is_lck", "bool", "flag"),
        C("n_games", "int", "number"),
        C("first_game_utc", "timestamp", "time"),
        C("last_game_utc", "timestamp", "time"),
    ),
    ("team_key",),
    "One row per team (key = Oracle's Elixir team id); name is the latest one seen.",
)

TEAM_ALIASES = TableSpec(
    "core_team_aliases",
    (
        C("source", "string", "text", nullable=False),
        C("alias_kind", "string", "text", nullable=False),
        C("alias", "string", "team_name", nullable=False),
        C("team_key", "string", "id", nullable=False),
        C("n_games", "int", "number"),
    ),
    ("source", "alias_kind", "alias"),
    "Every team name (kind name) or source team id (kind id) seen in a source, mapped to one team key.",
)

CHAMPIONS = TableSpec(
    "core_champions",
    (
        C("champion_id", "int", "id", nullable=False),
        C("name", "string", "champion"),
        C("alias", "string", "champion"),
        C("latest_patch", "string", "patch"),
    ),
    ("champion_id",),
    "Standard CommunityDragon champions (0 < id < 10000), name as of the latest patch holding the id.",
)

CHAMPION_ALIASES = TableSpec(
    "core_champion_aliases",
    (
        C("source", "string", "text", nullable=False),
        C("alias", "string", "champion", nullable=False),
        C("champion_id", "int", "id", nullable=False),
        C("match_kind", "string", "text"),
    ),
    ("source", "alias"),
    "Every champion name seen in a source, mapped to one champion id (exact name, else casefolded).",
)

PATCHES = TableSpec(
    "core_patches",
    (
        C("patch", "string", "patch", nullable=False),
        C("patch_major", "int", "number"),
        C("patch_minor", "int", "number"),
        C("cdragon_source_dir", "string", "text"),
        C("n_games", "int", "number"),
        C("first_game_utc", "timestamp", "time"),
        C("last_game_utc", "timestamp", "time"),
    ),
    ("patch",),
    "Canonical patches: those with games and those with a CommunityDragon snapshot.",
)

PARTICIPANTS = TableSpec(
    "core_game_participants",
    (
        C("game_id", "string", "id", nullable=False),
        C("side", "string", "text", nullable=False),
        C("champion_id", "int", "id", nullable=False),
        C("team_key", "string", "id"),
        C("role", "string", "text"),
        C("lp_unique_line", "string", "id"),
        C("lp_player_handle", "string", "person_handle"),
        C("oe_player_id", "string", "id"),
        C("oe_player_handle", "string", "person_handle"),
        C("grid_player_id", "string", "id"),
    ),
    ("game_id", "side", "champion_id"),
    "In-game handles and source ids of the same player for one (game, side, champion); no personal fields.",
)

ALL = (GAMES, TEAMS, TEAM_ALIASES, CHAMPIONS, CHAMPION_ALIASES, PATCHES, PARTICIPANTS)


def has_grid(column: str) -> bool:
    return bool(GRID_WORD_RE.search(column))


def specs() -> list[TableSpec]:
    """The full set (GRID included): what the default build writes."""
    return list(ALL)


def specs_for(*, with_grid: bool = True, player_crosswalk: bool = True) -> list[TableSpec]:
    out = []
    for s in ALL:
        if s is PARTICIPANTS and not player_crosswalk:
            continue
        if with_grid:
            out.append(s)
            continue
        cols = tuple(c for c in s.columns if not has_grid(c.name))
        out.append(TableSpec(s.name, cols, s.primary_key, s.description))
    return out
