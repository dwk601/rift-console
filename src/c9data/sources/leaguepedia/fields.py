"""Leaguepedia Cargo tables, scope filter and the field allow-lists.

Only the fields listed here may ever be requested. ``Link``, ``StatsPage``,
``Team{1,2}Players``, ``Casters*``, ``MVP``, ``InterviewWith``, ``Player1``,
``Player2`` and the ``Players``, ``MatchScheduleGame`` and ``TournamentRosters``
tables carry or embed real names and are never requested.
"""

from __future__ import annotations

import re

API_URL = "https://lol.fandom.com/api.php"
PAGE_LIMIT = 500
YEARS = (2025, 2026)
LCK_LEAGUE = "LoL Champions Korea"
INTERNATIONAL_LEAGUES = ("First Stand", "Mid-Season Invitational", "World Championship")

# table -> (cargo table, alias, unique order_by field)
TABLES = {
    "tournaments": ("Tournaments", "T", "OverviewPage"),
    "matches": ("MatchSchedule", "MS", "MatchId"),
    "games": ("ScoreboardGames", "SG", "GameId"),
    "players": ("ScoreboardPlayers", "SP", "UniqueLine"),
    "picks_bans": ("PicksAndBansS7", "PB", "UniqueLine"),
}

_TEAM_STATS = ("Dragons", "Barons", "Towers", "Gold", "Kills", "RiftHeralds", "VoidGrubs", "Atakhans", "Inhibitors")
_PB_SLOTS = range(1, 6)

ALLOW: dict[str, tuple[str, ...]] = {
    "tournaments": (
        "Name OverviewPage League Region Year DateStart Date TournamentLevel IsOfficial "
        "IsQualifier Split EventType"
    ).split(),
    "matches": (
        "MatchId OverviewPage Team1 Team2 Winner Team1Score Team2Score BestOf DateTime_UTC Tab Round "
        "Phase Patch MatchDay N_MatchInTab N_TabInPage IsTiebreaker IsNullified FF ShownName"
    ).split(),
    "games": (
        "GameId MatchId OverviewPage Tournament Team1 Team2 WinTeam LossTeam DateTime_UTC Team1Score "
        "Team2Score Winner Gamelength Gamelength_Number Team1Bans Team2Bans Team1Picks Team2Picks "
        + " ".join(f"Team{t}{s}" for t in (1, 2) for s in _TEAM_STATS)
        + " Patch LegacyPatch N_GameInMatch Gamename RiotPlatformGameId RiotVersion VOD"
    ).split(),
    "players": (
        "UniqueLine GameId MatchId OverviewPage Name Champion Kills Deaths Assists SummonerSpells Gold CS "
        "DamageToChampions VisionScore Items Trinket KeystoneRune PrimaryTree SecondaryTree Runes "
        "TeamKills TeamGold Team TeamVs PlayerWin DateTime_UTC Side Role Role_Number IngameRole"
    ).split(),
    "picks_bans": (
        "UniqueLine GameId MatchId OverviewPage Team1 Team2 Winner Team1Score Team2Score "
        + " ".join(f"Team{t}Ban{n}" for t in (1, 2) for n in _PB_SLOTS)
        + " "
        + " ".join(f"Team{t}Pick{n}" for t in (1, 2) for n in _PB_SLOTS)
        + " "
        + " ".join(f"Team{t}Role{n}" for t in (1, 2) for n in _PB_SLOTS)
        + " Team1PicksByRoleOrder Team2PicksByRoleOrder Phase IsComplete Tab N_GameInMatch"
    ).split(),
}

FORBIDDEN_FIELDS = (
    "Link", "StatsPage", "Team1Players", "Team2Players", "Casters", "CastersPBP", "CastersColor",
    "MVP", "InterviewWith", "Player1", "Player2",
)
FORBIDDEN_TABLES = ("Players", "MatchScheduleGame", "TournamentRosters")

_ALIAS_OVERRIDES = {"DateTime_UTC": "datetime_utc"}
_SNAKE_RE = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")


def alias(field: str) -> str:
    """Snake-case output name used as the Cargo alias and the raw key."""
    if field in _ALIAS_OVERRIDES:
        return _ALIAS_OVERRIDES[field]
    return re.sub(r"_+", "_", _SNAKE_RE.sub("_", field)).lower()


def scope_where(a: str) -> str:
    """The scope filter, on the Tournaments table aliased ``a``."""
    years = ",".join(str(y) for y in YEARS)
    intl = ",".join(f'"{x}"' for x in INTERNATIONAL_LEAGUES)
    return (
        f'{a}.Year IN ({years}) AND ({a}.League="{LCK_LEAGUE}" '
        f'OR ({a}.League IN ({intl}) AND {a}.Region="International"))'
    )
