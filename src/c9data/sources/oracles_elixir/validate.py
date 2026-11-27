"""Validate Oracle's Elixir tables and check them against their source record."""

from __future__ import annotations

import json
from pathlib import Path

import duckdb

from c9data import privacy
from c9data.validation import SourceReport
from c9data.registry import Context
from c9data.sources.oracles_elixir.tables import INTERNATIONAL, LEAGUES, YEARS, specs

# As measured 2026-11-24 (no source pin: differences are reported as DRIFT, never failed).
def _scalar(con: duckdb.DuckDBPyConnection, sql: str) -> int:
    return int(con.execute(sql).fetchone()[0])


def validate(ctx: Context) -> SourceReport:
    rep = SourceReport(ctx.source)
    d = ctx.processed
    spec_by_name = {s.name: s for s in specs()}
    missing = [n for n in spec_by_name if not (d / f"{n}.parquet").is_file()]
    rep.invariant("tables exist", not missing, f"missing {missing}" if missing else "")
    if missing:
        return rep

    con = duckdb.connect()
    try:
        for n in spec_by_name:
            con.execute(f"create view {n} as select * from read_parquet('{(d / f'{n}.parquet').as_posix()}')")
        for n, spec in spec_by_name.items():
            cols = [r[0] for r in con.execute(f"describe {n}").fetchall()]
            rep.invariant(f"{n}: columns equal spec", cols == spec.column_names)
            pk = ", ".join(spec.primary_key)
            dup = _scalar(con, f"select count(*) from (select 1 from {n} group by {pk} having count(*) > 1)")
            rep.invariant(f"{n}: primary key unique", dup == 0, f"{dup} duplicated keys")
            rep.counts[n] = _scalar(con, f"select count(*) from {n}")

        # exactly 12 rows per game: 2 team rows (Blue, Red) + 10 player rows (participants 1-10)
        bad_teams = _scalar(con, """select count(*) from oe_games g where
            (select count(*) from oe_game_teams t where t.game_id = g.game_id) != 2
            or (select count(distinct side) from oe_game_teams t where t.game_id = g.game_id) != 2""")
        bad_players = _scalar(con, """select count(*) from oe_games g where
            (select count(*) from oe_game_players p where p.game_id = g.game_id) != 10
            or (select count(distinct participant_id) from oe_game_players p
                where p.game_id = g.game_id and participant_id between 1 and 10) != 10""")
        rep.invariant("12 rows per game (2 team + 10 player)", bad_teams == 0 and bad_players == 0,
                      f"{bad_teams} games with bad team rows, {bad_players} with bad player rows")
        orphans = _scalar(con, """select (select count(*) from oe_game_teams where game_id not in (select game_id from oe_games))
            + (select count(*) from oe_game_players where game_id not in (select game_id from oe_games))""")
        rep.invariant("no team or player row without a game", orphans == 0, f"{orphans} orphan rows")

        leagues = ",".join(f"'{x}'" for x in LEAGUES)
        years = ",".join(str(y) for y in YEARS)
        out_of_scope = _scalar(con, f"select count(*) from oe_games where league not in ({leagues}) or year not in ({years})")
        rep.invariant("games only in scope leagues and years", out_of_scope == 0, f"{out_of_scope} games")

        lck_teams = _scalar(con, """select count(distinct team_id) from (
            select blue_team_id as team_id from oe_games where league = 'LCK'
            union select red_team_id from oe_games where league = 'LCK')""")
        rep.invariant("LCK games identify participating teams", lck_teams > 0)
        intl = ",".join(f"'{x}'" for x in INTERNATIONAL)
        no_lck = _scalar(con, f"""select count(*) from oe_games g where league in ({intl})
            and blue_team_id not in (select blue_team_id from oe_games where league = 'LCK'
                                     union select red_team_id from oe_games where league = 'LCK')
            and red_team_id not in (select blue_team_id from oe_games where league = 'LCK'
                                    union select red_team_id from oe_games where league = 'LCK')""")
        rep.invariant("every international game has an LCK team", no_lck == 0, f"{no_lck} games")

        null_ids = _scalar(con, """select
            (select count(*) from oe_games where blue_team_id is null or red_team_id is null or trim(blue_team_id) = ''
                or trim(red_team_id) = '' or winner_team_id is null)
            + (select count(*) from oe_game_teams where team_id is null or trim(team_id) = '')
            + (select count(*) from oe_game_players where team_id is null or player_id is null
                or trim(team_id) = '' or trim(player_id) = '')""")
        rep.invariant("no null or empty team or player ids", null_ids == 0, f"{null_ids} rows")

        inconsistent = _scalar(con, """select count(*) from oe_games g where
            g.blue_team_id != (select team_id from oe_game_teams t where t.game_id = g.game_id and side = 'Blue')
            or g.red_team_id != (select team_id from oe_game_teams t where t.game_id = g.game_id and side = 'Red')
            or (select count(*) from oe_game_teams t where t.game_id = g.game_id and win) != 1
            or g.winner_team_id != (select team_id from oe_game_teams t where t.game_id = g.game_id and win)""")
        rep.invariant("game winner and sides agree with team rows", inconsistent == 0, f"{inconsistent} games")

        handles = [r[0] for r in con.execute("select distinct player_handle from oe_game_players").fetchall()]
        paren = privacy.parenthesised_names(handles)
        rep.invariant("no person_handle shaped like 'Handle (Real Name)'", not paren, f"{len(paren)} values")
        rep.invariant("person_handle columns limited to in-game handle",
                      spec_by_name["oe_game_players"].columns_of_kind("person_handle") == ["player_handle"])

        rec_file = d / "_source.json"
        rep.invariant("_source.json present", rec_file.is_file())
        if rec_file.is_file():
            rec = json.loads(rec_file.read_text())
            st = rec.get("stats", {})
            rep.invariant("no repeated (gameid, participantid) conflict in the raw files",
                          st.get("duplicate_conflicts") == 0, f"{st.get('duplicate_conflicts')}")
            rep.invariant("source record counts equal tables", rec.get("counts") == rep.counts)
            rep.invariant("source record LCK team count matches scoped games", st.get("lck_team_ids") == lck_teams)
            for y, f in sorted(rec.get("files", {}).items()):
                rep.revisions[f"csv_{y}"] = f"{f['sha256'][:12]} last-modified {f.get('last_modified')}"
    finally:
        con.close()

    return rep
