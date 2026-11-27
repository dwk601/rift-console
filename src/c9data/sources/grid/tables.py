"""TableSpecs for the grid_* tables (LCK only). Ids are GRID ids; names are in-game handles only."""

from __future__ import annotations

from c9data.tables import Column as C
from c9data.tables import TableSpec


def _stats() -> tuple[C, ...]:
    return (
        C("kills", "int", "number"),
        C("deaths", "int", "number"),
        C("assists", "int", "number"),
        C("structures_destroyed", "int", "number"),
        C("net_worth", "float", "number"),
        C("total_money_earned", "float", "number"),
        C("damage_dealt", "float", "number"),
        C("damage_taken", "float", "number"),
        C("vision_score", "float", "number"),
        C("experience_points", "float", "number"),
        C("first_kill", "bool", "flag"),
    )


SERIES = TableSpec(
    "grid_series",
    (
        C("series_id", "string", "id", nullable=False),
        C("event", "string", "text"),
        C("stage", "string", "text"),
        C("scheduled_start", "timestamp", "time"),
        C("teams_label", "string", "text"),
        C("format", "string", "text"),
        C("series_started_at", "timestamp", "time"),
        C("series_finished", "bool", "flag"),
        C("series_valid", "bool", "flag"),
        C("n_sessions", "int", "number"),
        C("n_games", "int", "number"),
        C("series_winner_team_id", "string", "id"),
    ),
    ("series_id",),
    "One row per LCK GRID series; series_valid is GRID's valid flag at the end of the last feed session that holds games.",
)

GAMES = TableSpec(
    "grid_games",
    (
        C("game_id", "string", "id", nullable=False),
        C("series_id", "string", "id", nullable=False),
        C("session", "int", "number"),
        C("game_number", "int", "number"),
        C("map_name", "string", "text"),
        C("patch_raw", "string", "patch"),
        C("patch", "string", "patch"),
        C("patch_major", "int", "number"),
        C("patch_minor", "int", "number"),
        C("started_at", "timestamp", "time"),
        C("duration_seconds", "float", "number"),
        C("finished", "bool", "flag"),
        C("winner_team_id", "string", "id"),
        C("blue_team_id", "string", "id"),
        C("red_team_id", "string", "id"),
        C("series_valid", "bool", "flag"),
        C("n_players_with_character", "int", "number"),
    ),
    ("game_id",),
    "One row per game in the final series state; flags mark games that are not clean.",
)

GAME_TEAMS = TableSpec(
    "grid_game_teams",
    (
        C("game_id", "string", "id", nullable=False),
        C("team_id", "string", "id", nullable=False),
        C("series_id", "string", "id", nullable=False),
        C("side", "string", "text"),
        C("team_name", "string", "team_name"),
        C("won", "bool", "flag"),
        C("series_score", "int", "number"),
        *_stats(),
    ),
    ("game_id", "team_id"),
    "Team box score from the last full state of the feed session.",
)

GAME_PLAYERS = TableSpec(
    "grid_game_players",
    (
        C("game_id", "string", "id", nullable=False),
        C("player_id", "string", "id", nullable=False),
        C("series_id", "string", "id", nullable=False),
        C("team_id", "string", "id"),
        C("side", "string", "text"),
        C("player_name", "string", "person_handle"),
        C("character_id", "string", "id"),
        C("character_name", "string", "champion"),
        C("participation_status", "string", "text"),
        *_stats(),
        C("finished", "bool", "flag"),
        C("series_valid", "bool", "flag"),
        C("n_players_with_character", "int", "number"),
    ),
    ("game_id", "player_id"),
    "Players that have a character; in-game handles only (names stripped).",
)

DRAFT_ACTIONS = TableSpec(
    "grid_draft_actions",
    (
        C("game_id", "string", "id", nullable=False),
        C("sequence_number", "int", "number", nullable=False),
        C("series_id", "string", "id", nullable=False),
        C("action_type", "string", "text"),
        C("team_id", "string", "id"),
        C("side", "string", "text"),
        C("character_id", "string", "id"),
        C("character_name", "string", "champion"),
        C("occurred_at", "timestamp", "time"),
        C("event_id", "string", "id"),
    ),
    ("game_id", "sequence_number"),
    "Draft actions by LIFO replay with undo; equals the final state's draftActions (timestamps are minute-granular).",
)

_EVENT_BASE = (
    C("event_id", "string", "id", nullable=False),
    C("game_id", "string", "id", nullable=False),
    C("series_id", "string", "id", nullable=False),
    C("sequence_number", "int", "number"),
    C("occurred_at", "timestamp", "time"),
    C("clock_seconds", "float", "number"),
)

KILL_EVENTS = TableSpec(
    "grid_kill_events",
    (
        *_EVENT_BASE,
        C("killer_type", "string", "text"),
        C("killer_player_id", "string", "id"),
        C("killer_team_id", "string", "id"),
        C("victim_player_id", "string", "id"),
        C("victim_team_id", "string", "id"),
        C("killer_x", "float", "number"),
        C("killer_y", "float", "number"),
        C("victim_x", "float", "number"),
        C("victim_y", "float", "number"),
        C("assist_player_ids", "string", "text"),
        C("n_assists", "int", "number"),
    ),
    ("event_id",),
    "player-/team-/game-killed-player events; assist_player_ids is comma-joined.",
)

OBJECTIVE_EVENTS = TableSpec(
    "grid_objective_events",
    (
        *_EVENT_BASE,
        C("category", "string", "text"),
        C("objective_type", "string", "text"),
        C("actor_type", "string", "text"),
        C("player_id", "string", "id"),
        C("team_id", "string", "id"),
        C("x", "float", "number"),
        C("y", "float", "number"),
    ),
    ("event_id",),
    "category 'slay' (typed slays, generic slayDragon dropped) or 'plate' (union of player- and team-completed turret plate events).",
)

STRUCTURE_EVENTS = TableSpec(
    "grid_structure_events",
    (
        *_EVENT_BASE,
        C("structure_type", "string", "text"),
        C("structure_id", "string", "id"),
        C("structure_side", "string", "text"),
        C("actor_type", "string", "text"),
        C("player_id", "string", "id"),
        C("team_id", "string", "id"),
        C("x", "float", "number"),
        C("y", "float", "number"),
    ),
    ("event_id",),
    "{player,team}-destroyed-{tower,fortifier,base}; the duplicate *-completed-destroy* events are dropped.",
)

ALL = (SERIES, GAMES, GAME_TEAMS, GAME_PLAYERS, DRAFT_ACTIONS, KILL_EVENTS, OBJECTIVE_EVENTS, STRUCTURE_EVENTS)


def specs() -> list[TableSpec]:
    return list(ALL)
