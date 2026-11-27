"""Validate the structure, scope and source metadata of the gptilt tables. Reads only processed/gptilt."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq

from c9data.validation import SourceReport
from c9data.names import norm_key
from c9data.patch import parse_patch
from c9data.registry import Context
from c9data.sources.gptilt.fetch import REVISION_RE, SOURCE_JSON
from c9data.sources.gptilt.tables import (
    BY_NAME,
    INTERNATIONAL_LEAGUES,
    INTERNATIONAL_REGION,
    LCK_LEAGUE,
    PICK_BAN_SLOTS,
    SCOPE_YEARS,
    SIDES,
)


def _read(processed: Path, kind: str) -> list[dict[str, Any]]:
    return pq.read_table(processed / f"{BY_NAME[kind].name}.parquet").to_pylist()


def validate(ctx: Context) -> SourceReport:
    rep = SourceReport("gptilt")
    d = ctx.processed
    src_file = d / SOURCE_JSON
    source = json.loads(src_file.read_text()) if src_file.is_file() else {}
    rep.invariant("source file", bool(source), f"{SOURCE_JSON} missing")
    revision = source.get("revision")
    rep.invariant("revision is a commit sha", bool(revision and REVISION_RE.match(revision)), str(revision))
    if revision:
        rep.revisions["gptilt"] = revision

    tables: dict[str, list[dict[str, Any]]] = {}
    for kind, spec in BY_NAME.items():
        f = d / f"{spec.name}.parquet"
        if not f.is_file():
            rep.invariant(f"{spec.name} exists", False, str(f))
            continue
        schema = pq.read_schema(f)
        rep.invariant(f"{spec.name} schema", schema.equals(spec.schema), "schema differs from TableSpec")
        tables[kind] = _read(d, kind)
        rep.counts[spec.name] = len(tables[kind])
        keys = [tuple(r[k] for k in spec.primary_key) for r in tables[kind]]
        rep.invariant(f"{spec.name} keys unique", len(set(keys)) == len(keys), f"{len(keys) - len(set(keys))} duplicates")
    if len(tables) != len(BY_NAME):
        return rep
    T, M, G = tables["tournaments"], tables["matches"], tables["games"]
    tour = {t["tournament_id"]: t for t in T}
    match_ids = {m["match_id"] for m in M}

    bad_t = [t["tournament_id"] for t in T if not _scope_ok(t)]
    rep.invariant("tournaments in scope", not bad_t, f"{len(bad_t)} out of scope")
    rep.invariant("no game without a tournament row", all(g["tournament"] in tour for g in G),
                  f"{sum(g['tournament'] not in tour for g in G)} games")
    rep.invariant("no match without a tournament row", all(m["tournament"] in tour for m in M),
                  f"{sum(m['tournament'] not in tour for m in M)} matches")
    orphan = [g["game_id"] for g in G if g["match_id"] not in match_ids]
    rep.invariant("every scoped game's match exists", not orphan, f"{len(orphan)} games without a match")
    mt = {m["match_id"]: m["tournament"] for m in M}
    rep.invariant("game and match tournaments agree", all(mt.get(g["match_id"], g["tournament"]) == g["tournament"] for g in G))

    # team filter: LCK tournaments pass wholesale; international rows need one LCK team of that year
    lck: dict[str, set[str]] = {y: set() for y in SCOPE_YEARS}
    for t, a, b in (
        *((g["tournament"], g["team_blue"], g["team_red"]) for g in G),
        *((m["tournament"], m["team1"], m["team2"]) for m in M),
    ):
        if t in tour and tour[t]["league"] == LCK_LEAGUE:
            lck[str(tour[t]["year"])].update((norm_key(a), norm_key(b)))
    years = {str(t["year"]) for t in T}
    rep.invariant("LCK teams found in every scoped year", all(lck[y] for y in years if y in lck),
                  str({y: len(v) for y, v in lck.items()}))

    def intl_ok(tid: str, a: str, b: str) -> bool:
        t = tour.get(tid)
        return t is not None and (
            t["league"] == LCK_LEAGUE or bool({norm_key(a), norm_key(b)} & lck[str(t["year"])])
        )

    rep.invariant("international games have an LCK team", all(intl_ok(g["tournament"], g["team_blue"], g["team_red"]) for g in G))
    rep.invariant("international matches have an LCK team", all(intl_ok(m["tournament"], m["team1"], m["team2"]) for m in M))

    bad_patch = 0
    for g in G:
        try:
            if parse_patch(g["patch"]) is None:
                bad_patch += 1
        except ValueError:
            bad_patch += 1
    rep.invariant("every game patch parses", bad_patch == 0, f"{bad_patch} games")
    rep.invariant("game winner is a side's team",
                  all(g["winner"] in (g["team_blue"], g["team_red"]) for g in G))
    rep.invariant("riot_game_id set and unique", all(g["riot_game_id"] for g in G)
                  and len({g["riot_game_id"] for g in G}) == len(G))
    picks_ok = all(g[f"picks_{s}_{i}"] for g in G for s in SIDES for i in range(1, PICK_BAN_SLOTS + 1))
    rep.invariant("every pick is filled", picks_ok)
    rep.invariant("match winner is 1 or 2", all(m["winner"] in (1, 2) for m in M))

    stats = source.get("stats", {})
    expected = {f"scope_{name}": len(rows) for name, rows in tables.items()}
    rep.invariant("stats agree with tables", all(stats.get(name) == n for name, n in expected.items()))
    return rep


def _scope_ok(t: dict[str, Any]) -> bool:
    if str(t["year"]) not in SCOPE_YEARS:
        return False
    return t["league"] == LCK_LEAGUE or (
        t["league"] in INTERNATIONAL_LEAGUES and t["region"] == INTERNATIONAL_REGION
    )
