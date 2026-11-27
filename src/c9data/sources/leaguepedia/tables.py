"""Table specs for the normalized Leaguepedia tables (``lp_*``)."""

from __future__ import annotations

from c9data.tables import Column, TableSpec

TABLE_NAMES = ("lp_tournaments", "lp_matches", "lp_games", "lp_game_players", "lp_draft_actions")


def _c(name: str, dtype: str = "string", kind: str = "text") -> Column:
    return Column(name, dtype, kind)


def _team_stats(n: int) -> list[Column]:
    cols = []
    for stat in ("dragons", "barons", "towers", "gold", "kills", "rift_heralds", "void_grubs", "atakhans", "inhibitors"):
        cols.append(_c(f"team{n}_{stat}", "int", "number"))
    return cols


TOURNAMENTS = TableSpec(
    "lp_tournaments",
    (
        _c("overview_page", kind="id"),
        _c("name"),
        _c("league"),
        _c("region"),
        _c("year", "int", "number"),
        _c("date_start", "date", "time"),
        _c("date", "date", "time"),
        _c("tournament_level"),
        _c("is_official", "bool", "flag"),
        _c("is_qualifier", "bool", "flag"),
        _c("split"),
        _c("event_type"),
    ),
    ("overview_page",),
    "Leaguepedia tournaments in scope (LCK and international events, 2025-2026).",
)

MATCHES = TableSpec(
    "lp_matches",
    (
        _c("match_id", kind="id"),
        _c("overview_page", kind="id"),
        _c("team1", kind="team_name"),
        _c("team2", kind="team_name"),
        _c("winner", "int", "number"),
        _c("team1_score", "int", "number"),
        _c("team2_score", "int", "number"),
        _c("best_of", "int", "number"),
        _c("datetime_utc", "timestamp", "time"),
        _c("tab"),
        _c("round"),
        _c("phase"),
        _c("patch", kind="patch"),
        _c("patch_canonical", kind="patch"),
        _c("patch_major", "int", "number"),
        _c("patch_minor", "int", "number"),
        _c("match_day", "int", "number"),
        _c("n_match_in_tab", "int", "number"),
        _c("n_tab_in_page", "int", "number"),
        _c("is_tiebreaker", "bool", "flag"),
        _c("is_nullified", "bool", "flag"),
        _c("ff"),
        _c("shown_name"),
    ),
    ("match_id",),
    "Leaguepedia matches with at least one LCK team of that year.",
)

GAMES = TableSpec(
    "lp_games",
    (
        _c("game_id", kind="id"),
        _c("match_id", kind="id"),
        _c("overview_page", kind="id"),
        _c("tournament"),
        _c("team1", kind="team_name"),
        _c("team2", kind="team_name"),
        _c("win_team", kind="team_name"),
        _c("loss_team", kind="team_name"),
        _c("datetime_utc", "timestamp", "time"),
        _c("team1_score", "int", "number"),
        _c("team2_score", "int", "number"),
        _c("winner", "int", "number"),
        _c("gamelength"),
        _c("gamelength_number", "float", "number"),
        _c("team1_bans", kind="champion"),
        _c("team2_bans", kind="champion"),
        _c("team1_picks", kind="champion"),
        _c("team2_picks", kind="champion"),
        *_team_stats(1),
        *_team_stats(2),
        _c("patch", kind="patch"),
        _c("legacy_patch", kind="patch"),
        _c("patch_canonical", kind="patch"),
        _c("patch_major", "int", "number"),
        _c("patch_minor", "int", "number"),
        _c("n_game_in_match", "int", "number"),
        _c("gamename"),
        _c("riot_platform_game_id", kind="id"),
        _c("riot_version"),
        _c("vod"),
    ),
    ("game_id",),
    "Leaguepedia scoreboard games with at least one LCK team of that year.",
)

GAME_PLAYERS = TableSpec(
    "lp_game_players",
    (
        _c("unique_line", kind="id"),
        _c("game_id", kind="id"),
        _c("match_id", kind="id"),
        _c("overview_page", kind="id"),
        _c("name", kind="person_handle"),
        _c("champion", kind="champion"),
        _c("kills", "int", "number"),
        _c("deaths", "int", "number"),
        _c("assists", "int", "number"),
        _c("summoner_spells"),
        _c("gold", "int", "number"),
        _c("cs", "int", "number"),
        _c("damage_to_champions", "int", "number"),
        _c("vision_score", "int", "number"),
        _c("items"),
        _c("trinket"),
        _c("keystone_rune"),
        _c("primary_tree"),
        _c("secondary_tree"),
        _c("runes"),
        _c("team_kills", "int", "number"),
        _c("team_gold", "int", "number"),
        _c("team", kind="team_name"),
        _c("team_vs", kind="team_name"),
        _c("player_win", "bool", "flag"),
        _c("datetime_utc", "timestamp", "time"),
        _c("side", "int", "number"),
        _c("role"),
        _c("role_number", "int", "number"),
        _c("ingame_role"),
    ),
    ("unique_line",),
    "One row per player per game (in-game handles only), games in lp_games.",
)

DRAFT_ACTIONS = TableSpec(
    "lp_draft_actions",
    (
        _c("game_id", kind="id"),
        _c("side", "int", "number"),
        _c("action", kind="text"),
        _c("slot", "int", "number"),
        _c("pb_team_number", "int", "number"),
        _c("match_id", kind="id"),
        _c("overview_page", kind="id"),
        _c("team", kind="team_name"),
        _c("champion", kind="champion"),
        _c("role"),
        _c("is_complete", "bool", "flag"),
        _c("pb_unique_line", kind="id"),
    ),
    ("game_id", "side", "action", "slot"),
    "Ban and pick slots (10 bans, 10 picks per game; missed bans are NULL), games in lp_games. side is the lp_games side (1 = team1 = blue).",
)


def specs() -> list[TableSpec]:
    return [TOURNAMENTS, MATCHES, GAMES, GAME_PLAYERS, DRAFT_ACTIONS]
