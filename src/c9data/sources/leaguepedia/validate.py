"""Validate processed Leaguepedia tables against their schema and source record."""

from __future__ import annotations

import json

import duckdb
import pyarrow.parquet as pq

from c9data import privacy
from c9data.validation import SourceReport
from c9data.registry import Context
from c9data.sources.leaguepedia import fields as F
from c9data.sources.leaguepedia import tables as T

MAX_COLD_QUERIES = 60
PLAYERS_PER_GAME = 10
DRAFT_ROWS_PER_GAME = 20

# As measured 2026-11-24. No pin exists for this source: drift is reported, never failed.
def _side_mismatches(con: duckdb.DuckDBPyConnection) -> list[tuple[str, int]]:
    """(game, side) pairs where draft picks, scoreboard picks and player champions are not the same set."""
    draft: dict[tuple[str, int], set[str]] = {}
    for g, side, c in con.execute(
        "select game_id, side, champion from lp_draft_actions where action = 'pick' and champion is not null"
    ).fetchall():
        draft.setdefault((g, side), set()).add(c.casefold())
    players: dict[tuple[str, int], set[str]] = {}
    for g, side, c in con.execute(
        "select game_id, side, champion from lp_game_players where champion is not null"
    ).fetchall():
        players.setdefault((g, side), set()).add(c.casefold())
    bad = []
    for g, t1, t2 in con.execute("select game_id, team1_picks, team2_picks from lp_games").fetchall():
        for side, listed in ((1, t1), (2, t2)):
            picks = {x.strip().casefold() for x in (listed or "").split(",") if x.strip()}
            if not (picks == draft.get((g, side), set()) == players.get((g, side), set())):
                bad.append((g, side))
    return bad


def validate(ctx: Context) -> SourceReport:
    rep = SourceReport("leaguepedia")
    d = ctx.processed
    specs = {s.name: s for s in T.specs()}
    files = {n: d / f"{n}.parquet" for n in specs}
    missing = [n for n, f in files.items() if not f.is_file()]
    rep.invariant("tables exist", not missing, f"missing {missing}")
    src_file = d / "_source.json"
    rep.invariant("_source.json exists", src_file.is_file())
    if missing or not src_file.is_file():
        return rep
    src = json.loads(src_file.read_text())

    for n, spec in specs.items():
        schema = pq.read_schema(files[n])
        rep.invariant(f"{n}: columns equal spec", schema.names == spec.column_names, str(schema.names))
        rep.invariant(f"{n}: privacy column names", not privacy.check_columns(schema.names))

    con = duckdb.connect()
    try:
        for n, f in files.items():
            con.execute(f"create view {n} as select * from read_parquet('{f.as_posix()}')")

        def scalar(sql: str) -> int:
            return int(con.execute(sql).fetchall()[0][0])

        counts = {n: scalar(f"select count(*) from {n}") for n in specs}
        rep.counts.update(counts)
        for n, spec in specs.items():
            pk = ", ".join(spec.primary_key)
            dup = scalar(f"select count(*) from (select {pk} from {n} group by {pk} having count(*) > 1)")
            rep.invariant(f"{n}: primary key unique", dup == 0, f"{dup} duplicated keys")

        agg, raw = src.get("aggregate_counts", {}), src.get("raw_rows", {})
        rep.invariant(
            "paged rows equal aggregate COUNT(*) per table",
            bool(agg) and set(agg) == set(F.TABLES) and agg == raw,
            f"aggregate {agg} vs paged {raw}",
        )
        q = src.get("cold_run_queries", 10**9)
        rep.invariant("cold run makes at most 60 requests excluding retries", q <= MAX_COLD_QUERIES, f"{q} queries")

        bad_patch = scalar(
            "select count(*) from lp_games where patch_canonical is distinct from legacy_patch"
        )
        rep.invariant("normalized patch equals LegacyPatch on every game", bad_patch == 0, f"{bad_patch} rows differ")
        no_match = scalar(
            "select count(*) from lp_games g where not exists (select 1 from lp_matches m where m.match_id = g.match_id)"
        )
        rep.invariant("every lp_games.match_id exists in lp_matches", no_match == 0, f"{no_match} games")
        no_tour = scalar(
            "select count(*) from lp_games g where not exists (select 1 from lp_tournaments t where t.overview_page = g.overview_page)"
        )
        rep.invariant("every game has a tournament", no_tour == 0, f"{no_tour} games")
        for t in ("lp_game_players", "lp_draft_actions"):
            orphan = scalar(
                f"select count(*) from {t} p where not exists (select 1 from lp_games g where g.game_id = p.game_id)"
            )
            rep.invariant(f"every {t} row has a game", orphan == 0, f"{orphan} rows")
        for t, k in (("lp_game_players", PLAYERS_PER_GAME), ("lp_draft_actions", DRAFT_ROWS_PER_GAME)):
            off = scalar(
                f"select count(*) from lp_games g where (select count(*) from {t} p where p.game_id = g.game_id) <> {k}"
            )
            rep.invariant(f"{k} {t} rows per game", off == 0, f"{off} games differ")

        bad_sides = _side_mismatches(con)
        rep.invariant(
            "per game and side: draft picks equal lp_games team{side}_picks and lp_game_players champions",
            not bad_sides,
            f"{len(bad_sides)} (game, side) pairs differ",
        )

        orphans = src.get("orphan_pick_bans", [])
        draft_ids = {k for (k,) in con.execute("select distinct pb_unique_line from lp_draft_actions").fetchall()}
        rep.invariant("orphan pick/ban rows are excluded from draft actions", draft_ids.isdisjoint(orphans))

        for n, spec in specs.items():
            for col in spec.columns_of_kind("person_handle"):
                bad = [
                    r[0]
                    for r in con.execute(f'select distinct "{col}" from {n} where "{col}" is not null').fetchall()
                    if privacy.parenthesised_names([r[0]])
                ]
                rep.invariant(f"{n}.{col}: no 'Handle (Name)' cells", not bad, f"{len(bad)} values")

    finally:
        con.close()
    rep.counts["orphan_pick_bans"] = len(orphans)
    rep.revisions["fetched_at"] = str(src.get("fetched_at"))
    return rep
