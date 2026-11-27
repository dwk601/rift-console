"""Table specs and the Oracle's Elixir column maps (raw header -> our column).

Oracle's Elixir ships one row per participant: ten player rows (participantid 1-10) and
two team rows (100 blue, 200 red) per game. Team-level columns are read from the team
rows and player-level columns from the player rows. Player rows hold only in-game handles
and Oracle's Elixir ids; the raw ``url`` column is never read.
"""

from __future__ import annotations

from dataclasses import dataclass

from c9data.tables import Column, TableSpec

LEAGUES = ("LCK", "FST", "MSI", "WLDs")
INTERNATIONAL = ("FST", "MSI", "WLDs")
YEARS = (2025, 2026)
TEAM_PARTICIPANTS = {100: "Blue", 200: "Red"}
PLAYER_PARTICIPANTS = tuple(range(1, 11))
POSITIONS = ("top", "jng", "mid", "bot", "sup")


@dataclass(frozen=True)
class Field:
    raw: str  # raw header
    name: str  # our column
    dtype: str  # string | int | float | bool

    @property
    def kind(self) -> str:
        return {"int": "number", "float": "number", "bool": "flag"}.get(self.dtype, "text")


def _f(dtype: str, *pairs: tuple[str, str] | str) -> list[Field]:
    out = []
    for p in pairs:
        raw, name = (p, p) if isinstance(p, str) else p
        out.append(Field(raw, name, dtype))
    return out


def _timed(minutes: tuple[int, ...] = (10, 15, 20, 25)) -> list[Field]:
    out: list[Field] = []
    for m in minutes:
        out += _f("int", *[f"{p}{s}at{m}" for p in ("", "opp_") for s in ("gold", "xp", "cs")])
        out += _f("int", *[f"{s}diffat{m}" for s in ("gold", "xp", "cs")])
        out += _f("int", *[f"{p}{s}at{m}" for p in ("", "opp_") for s in ("kills", "assists", "deaths")])
    return out


_DRAKES = ("infernals", "mountains", "clouds", "oceans", "chemtechs", "hextechs")

TEAM_FIELDS: list[Field] = (
    _f("bool", ("firstPick", "first_pick"), "firstblood", "firstdragon", "firstherald", "firstbaron", "firsttower",
       "firstmidtower", "firsttothreetowers")
    + _f("int", "kills", "deaths", "assists", "doublekills", "triplekills", "quadrakills", "pentakills",
         "dragons", "opp_dragons", "elementaldrakes", "opp_elementaldrakes", *_DRAKES,
         ("dragons (type unknown)", "dragons_unknown"), "elders", "opp_elders", "heralds", "opp_heralds",
         "void_grubs", "opp_void_grubs", "barons", "opp_barons", "atakhans", "opp_atakhans",
         "towers", "opp_towers", "turretplates", "opp_turretplates", "inhibitors", "opp_inhibitors",
         "damagetochampions", "damagetotowers", "wardsplaced", "wardskilled", "controlwardsbought", "visionscore",
         "totalgold", "earnedgold", "goldspent", "minionkills", "monsterkills")
    + _f("float", ("team kpm", "team_kpm"), "ckpm", "dpm", "damagetakenperminute", "damagemitigatedperminute",
         "wpm", "wcpm", "vspm", ("earned gpm", "earned_gpm"), "gspd", "gpr", "cspm")
    + _timed()
)

PLAYER_FIELDS: list[Field] = (
    _f("bool", "firstblood", "firstbloodkill", "firstbloodassist", "firstbloodvictim")
    + _f("int", "kills", "deaths", "assists", "doublekills", "triplekills", "quadrakills", "pentakills",
         "damagetochampions", "damagetotowers", "wardsplaced", "wardskilled", "controlwardsbought", "visionscore",
         "totalgold", "earnedgold", "goldspent", ("total cs", "total_cs"), "minionkills", "monsterkills")
    + _f("float", "dpm", "damageshare", "damagetakenperminute", "damagemitigatedperminute", "wpm", "wcpm", "vspm",
         ("earned gpm", "earned_gpm"), "earnedgoldshare", "cspm")
    + _timed()
)

GAME_HEADS = ("league", "year", "split", "playoffs", "date", "game", "patch", "datacompleteness")


def _col(f: Field) -> Column:
    return Column(f.name, f.dtype, f.kind)


def _fields_cols(fields: list[Field]) -> tuple[Column, ...]:
    return tuple(_col(f) for f in fields)


def _bans_picks() -> tuple[Column, ...]:
    return tuple(Column(f"{k}{i}", "string", "champion") for k in ("ban", "pick") for i in range(1, 6))


GAMES = TableSpec(
    "oe_games",
    (
        Column("game_id", "string", "id", nullable=False),
        Column("league", "string", "text", nullable=False),
        Column("year", "int", "number", nullable=False),
        Column("split", "string", "text"),
        Column("playoffs", "bool", "flag", nullable=False),
        Column("game_date", "timestamp", "time", nullable=False),
        Column("game_number", "int", "number", nullable=False),
        Column("patch_raw", "string", "patch"),
        Column("patch", "string", "patch"),
        Column("patch_major", "int", "number"),
        Column("patch_minor", "int", "number"),
        Column("data_complete", "bool", "flag", nullable=False),
        Column("game_length_s", "int", "number", nullable=False),
        Column("blue_team_id", "string", "id", nullable=False),
        Column("red_team_id", "string", "id", nullable=False),
        Column("winner_team_id", "string", "id", nullable=False),
        Column("winner_side", "string", "text", nullable=False),
        Column("source_file_year", "int", "number", nullable=False),
    ),
    ("game_id",),
    "One row per game (Oracle's Elixir gameid). LCK 2025-2026 plus international games with an LCK team.",
)

TEAMS = TableSpec(
    "oe_game_teams",
    (
        Column("game_id", "string", "id", nullable=False),
        Column("side", "string", "text", nullable=False),
        Column("team_id", "string", "id", nullable=False),
        Column("team_name", "string", "team_name", nullable=False),
        Column("win", "bool", "flag", nullable=False),
        *_bans_picks(),
        *_fields_cols(TEAM_FIELDS),
    ),
    ("game_id", "side"),
    "One row per team per game (the participantid 100/200 rows), with team-level totals.",
)

PLAYERS = TableSpec(
    "oe_game_players",
    (
        Column("game_id", "string", "id", nullable=False),
        Column("participant_id", "int", "number", nullable=False),
        Column("side", "string", "text", nullable=False),
        Column("position", "string", "text", nullable=False),
        Column("player_id", "string", "id", nullable=False),
        Column("player_handle", "string", "person_handle", nullable=False),
        Column("team_id", "string", "id", nullable=False),
        Column("team_name", "string", "team_name", nullable=False),
        Column("champion", "string", "champion", nullable=False),
        Column("win", "bool", "flag", nullable=False),
        *_fields_cols(PLAYER_FIELDS),
    ),
    ("game_id", "participant_id"),
    "One row per player per game (participantid 1-10); in-game handle and Oracle's Elixir ids only.",
)


def specs() -> list[TableSpec]:
    return [GAMES, TEAMS, PLAYERS]
