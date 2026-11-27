"""Synthetic Cargo transport and data (invented names and ids only)."""

from __future__ import annotations

import json
from urllib.parse import parse_qs

import httpx
import pytest

from c9data.sources.leaguepedia import fields as F
from c9data.sources.leaguepedia import tables as T

LCK = F.LCK_LEAGUE
SPEC_FOR = {"tournaments": T.TOURNAMENTS, "matches": T.MATCHES, "games": T.GAMES, "players": T.GAME_PLAYERS}
_DEFAULT = {
    "int": "1", "float": "1.5", "bool": "0", "timestamp": "2025-03-16 08:00:00", "date": "2025-03-16",
    "string": "t",
}


def raw(table: str, **over: str) -> dict[str, str]:
    """A raw row keyed by alias, with parseable defaults."""
    if table == "picks_bans":
        row = {F.alias(f): "" for f in F.ALLOW[table]}
        row["is_complete"] = "1"
    else:
        row = {c.name: _DEFAULT[c.dtype] for c in SPEC_FOR[table].columns}
        for k in ("patch_canonical", "patch_major", "patch_minor"):
            row.pop(k, None)
    row.update(over)
    return row


def dataset() -> dict[str, list[dict[str, str]]]:
    tour = [
        raw("tournaments", overview_page="T-LCK", league=LCK, year="2025", region="Korea"),
        raw("tournaments", overview_page="T-WLD", league="World Championship", year="2025", region="International"),
    ]
    matches = [
        raw("matches", match_id="M1", overview_page="T-LCK", team1="Alpha Esports", team2="Beta Gaming", patch="25.05"),
        raw("matches", match_id="M2", overview_page="T-WLD", team1="Alpha Esports", team2="Gamma Club", patch="25.S1.2"),
        raw("matches", match_id="M3", overview_page="T-WLD", team1="Gamma Club", team2="Delta Crew", patch=""),
    ]
    def picks(g: str, side: int) -> list[str]:
        return [f"{g}S{side}P{n}" for n in range(1, 6)]

    games = [
        raw("games", game_id="G1", match_id="M1", overview_page="T-LCK", team1="Alpha Esports", team2="Beta Gaming",
            patch="25.05", legacy_patch="15.5", team1_picks=",".join(picks("G1", 1)), team2_picks=",".join(picks("G1", 2))),
        raw("games", game_id="G2", match_id="M2", overview_page="T-WLD", team1="Alpha Esports", team2="Gamma Club",
            patch="25.S1.2", legacy_patch="15.2", team1_picks=",".join(picks("G2", 1)), team2_picks=",".join(picks("G2", 2))),
        raw("games", game_id="G3", match_id="M3", overview_page="T-WLD", team1="Gamma Club", team2="Delta Crew",
            patch="", legacy_patch="", team1_picks=",".join(picks("G3", 1)), team2_picks=",".join(picks("G3", 2))),
    ]
    players = [
        raw("players", unique_line=f"{g}-{i}", game_id=g, match_id=m, overview_page=o, name=f"handle{i}",
            side=str(1 + i // 5), champion=picks(g, 1 + i // 5)[i % 5])
        for g, m, o in (("G1", "M1", "T-LCK"), ("G2", "M2", "T-WLD"), ("G3", "M3", "T-WLD"))
        for i in range(10)
    ]

    def pb(g, m, o, name1, name2, p1, p2):
        row = raw("picks_bans", unique_line=f"pb-{g}", game_id=g, match_id=m, overview_page=o, team1=name1, team2=name2)
        for t, ps in ((1, p1), (2, p2)):
            for n in range(1, 6):
                row[f"team{t}_ban{n}"] = "None" if (t, n) == (1, 5) else f"B{g}{t}{n}"
                row[f"team{t}_pick{n}"] = ps[n - 1]
                row[f"team{t}_role{n}"] = "Top"
        return row

    pbs = [
        # G1: pick/ban order swapped against the scoreboard; team names identify it
        pb("G1", "M1", "T-LCK", "Beta Gaming", "Alpha Esports", picks("G1", 2), picks("G1", 1)),
        # G2: swapped, and the names differ from the scoreboard's; the pick sets identify it
        pb("G2", "M2", "T-WLD", "GAM", "ALP", picks("G2", 2), picks("G2", 1)),
        pb("G3", "M3", "T-WLD", "Gamma Club", "Delta Crew", picks("G3", 1), picks("G3", 2)),
        pb("G9", "M9", "T-LCK", "Alpha Esports", "Beta Gaming", picks("G9", 1), picks("G9", 2)),
    ]
    return {"tournaments": tour, "matches": matches, "games": games, "players": players, "picks_bans": pbs}


class FakeCargo(httpx.BaseTransport):
    """Serves a dataset page by page, honouring fields/limit/offset; records every request."""

    def __init__(self, data: dict[str, list[dict[str, str]]], script: list[dict] | None = None):
        self.data = data
        self.script = list(script or [])
        self.calls: list[dict[str, str]] = []

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        q = {k: v[0] for k, v in parse_qs(request.url.query.decode()).items()}
        self.calls.append(q)
        if self.script:
            return httpx.Response(200, json=self.script.pop(0), request=request)
        first = q["tables"].split(",")[0].split("=")[0]
        table = next(t for t, (c, _, _) in F.TABLES.items() if c == first)
        rows = self.data[table]
        if q["fields"].startswith("COUNT("):
            return httpx.Response(200, json={"cargoquery": [{"title": {"n": str(len(rows))}}]}, request=request)
        wanted = [f.split(".", 1)[1].split("=") for f in q["fields"].split(",")]
        off, lim = int(q["offset"]), int(q["limit"])
        page = [{"title": {alias: r.get(alias, "") for _, alias in wanted}} for r in rows[off : off + lim]]
        if page:
            page[0]["title"]["year__precision"] = "0"
        return httpx.Response(200, json={"cargoquery": page}, request=request)


@pytest.fixture
def synthetic():
    return dataset()


@pytest.fixture
def make_transport():
    return FakeCargo


@pytest.fixture
def raw_row():
    return raw
