"""Hand-written synthetic gptilt rows (invented ids and names)."""

from __future__ import annotations

import io

import pyarrow as pa
import pyarrow.parquet as pq

from c9data.sources.gptilt.tables import RAW_COLUMNS

REV = "a" * 40


def tournament(tid, league="LoL Champions Korea", region="Korea", year="2025", **kw):
    row = dict(tournament_id=tid, name=f"{tid} name", league=league, region=region, split="",
               year=year, tier="Primary", date_start="2025-01-15", date_end="2025-02-23",
               source_url=f"https://example.invalid/{tid}")
    row.update(kw)
    return row


def match(mid, tid, t1, t2, **kw):
    row = dict(match_id=mid, tournament=tid, tab="Finals", team1=t1, team2=t2, team1_score="2",
               team2_score="1", winner="1", best_of="3", datetime_utc="2025-01-20 08:00:00",
               source_url="https://example.invalid/m")
    row.update(kw)
    return row


def game(gid, mid, tid, blue, red, n="1", **kw):
    row = dict(game_id=gid, match_id=mid, tournament=tid, game_number=n,
               datetime_utc="2025-01-20 08:30:00", patch="25.01", team_blue=blue, team_red=red,
               winner=blue, picks_blue=["A", "B", "C", "D", "E"], picks_red=["F", "G", "H", "I", "J"],
               bans_blue=["K", "L", "M", "N", "O"], bans_red=["P", "Q", "R", "S", "None"],
               gamelength="31:07", riot_game_id=f"RID_{gid}", vod="https://example.invalid/v",
               source_url="https://example.invalid/g")
    row.update(kw)
    return row


def world():
    """LCK 2025 (teams Alpha, Beta), international 2025 (Alpha, Gamma / Gamma, Delta), noise."""
    T = [
        tournament("T_lck"),
        tournament("T_msi", league="Mid-Season Invitational", region="International"),
        tournament("T_old", year="2024"),
        tournament("T_cn", league="World Championship", region="China"),
        tournament("T_other", league="LEC", region="Europe"),
    ]
    M = [
        match("M1", "T_lck", "Alpha", "Beta"),
        match("M2", "T_msi", "Alpha ", "Gamma"),  # trailing space still matches
        match("M3", "T_msi", "Gamma", "Delta"),  # no LCK team: dropped
        match("M4", "T_old", "Alpha", "Beta"),
        match("M5", "T_cn", "Alpha", "Beta"),
    ]
    G = [
        game("G1", "M1", "T_lck", "Alpha", "Beta"),
        game("G2", "M2", "T_msi", "Gamma", "Alpha", patch="25.S1.2"),
        game("G3", "M3", "T_msi", "Gamma", "Delta"),
        game("G4", "M4", "T_old", "Alpha", "Beta"),
        game("G5", "M5", "T_cn", "Alpha", "Beta"),
    ]
    return T, M, G


def _parquet(rows, kind) -> bytes:
    cols = RAW_COLUMNS[kind]
    table = pa.table({c: [r[c] for r in rows] for c in cols})
    buf = io.BytesIO()
    pq.write_table(table, buf)
    return buf.getvalue()


def raw_bytes(T, M, G) -> dict[str, bytes]:
    return {"tournaments": _parquet(T, "tournaments"), "matches": _parquet(M, "matches"),
            "games": _parquet(G, "games")}
