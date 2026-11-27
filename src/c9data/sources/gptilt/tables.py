"""gptilt table specs and source constants (HuggingFace dataset gptilt/lol-esports-matches)."""

from __future__ import annotations

from c9data.tables import Column, TableSpec

HF_REPO = "gptilt/lol-esports-matches"
DEFAULT_REVISION = "5bffe7a5c07e945a7e177a6ca97a4f6232c9f03b"
RAW_FILES = {
    "tournaments": "tournaments/tournaments.parquet",
    "matches": "matches/matches.parquet",
    "games": "games/games.parquet",
}
SIDES = ("blue", "red")
PICK_BAN_SLOTS = 5

# Scope: LCK, plus the international events LCK teams play, in these years.
SCOPE_YEARS = ("2025", "2026")
LCK_LEAGUE = "LoL Champions Korea"
INTERNATIONAL_LEAGUES = ("First Stand", "Mid-Season Invitational", "World Championship")
INTERNATIONAL_REGION = "International"

RAW_COLUMNS = {
    "tournaments": (
        "tournament_id", "name", "league", "region", "split", "year", "tier",
        "date_start", "date_end", "source_url",
    ),
    "matches": (
        "match_id", "tournament", "tab", "team1", "team2", "team1_score", "team2_score",
        "winner", "best_of", "datetime_utc", "source_url",
    ),
    "games": (
        "game_id", "match_id", "tournament", "game_number", "datetime_utc", "patch",
        "team_blue", "team_red", "winner", "picks_blue", "picks_red", "bans_blue", "bans_red",
        "gamelength", "riot_game_id", "vod", "source_url",
    ),
}


def _pick_ban_columns() -> tuple[Column, ...]:
    return tuple(
        Column(f"{kind}_{side}_{i}", kind="champion")
        for kind in ("picks", "bans")
        for side in SIDES
        for i in range(1, PICK_BAN_SLOTS + 1)
    )


TOURNAMENTS = TableSpec(
    "gptilt_tournaments",
    (
        Column("tournament_id", kind="id", nullable=False),
        Column("name", nullable=False),
        Column("league", nullable=False),
        Column("region", nullable=False),
        Column("split"),
        Column("year", "int", "number", nullable=False),
        Column("tier"),
        Column("date_start", "date", "time"),
        Column("date_end", "date", "time"),
        Column("source_url"),
    ),
    ("tournament_id",),
    "Scoped tournaments (LCK and international events, 2025-2026); tournament_id is the Leaguepedia OverviewPage.",
)

MATCHES = TableSpec(
    "gptilt_matches",
    (
        Column("match_id", kind="id", nullable=False),
        Column("tournament", kind="id", nullable=False),
        Column("tab"),
        Column("team1", kind="team_name", nullable=False),
        Column("team2", kind="team_name", nullable=False),
        Column("team1_score", "int", "number"),
        Column("team2_score", "int", "number"),
        Column("winner", "int", "number"),
        Column("best_of", "int", "number"),
        Column("datetime_utc", "timestamp", "time"),
        Column("source_url"),
    ),
    ("match_id",),
    "Matches of scoped tournaments with at least one LCK team (LCK teams are those seen in that year's LCK tournaments).",
)

GAMES = TableSpec(
    "gptilt_games",
    (
        Column("game_id", kind="id", nullable=False),
        Column("match_id", kind="id", nullable=False),
        Column("tournament", kind="id", nullable=False),
        Column("game_number", "int", "number"),
        Column("datetime_utc", "timestamp", "time"),
        Column("patch", kind="patch"),
        Column("team_blue", kind="team_name", nullable=False),
        Column("team_red", kind="team_name", nullable=False),
        Column("winner", kind="team_name"),
        *_pick_ban_columns(),
        Column("gamelength_seconds", "int", "number"),
        Column("riot_game_id", kind="id"),
        Column("vod"),
        Column("source_url"),
    ),
    ("game_id",),
    "Games of the scoped matches; game_id is the Leaguepedia GameId, riot_game_id the RiotPlatformGameId. "
    "Picks and bans are in draft-list order; a missed ban is NULL.",
)

BY_NAME = {"tournaments": TOURNAMENTS, "matches": MATCHES, "games": GAMES}


def specs() -> list[TableSpec]:
    return [TOURNAMENTS, MATCHES, GAMES]
