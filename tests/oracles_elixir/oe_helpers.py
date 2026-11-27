"""Synthetic Oracle's Elixir rows with invented ids (no real data)."""

from __future__ import annotations

POSITIONS = ["top", "jng", "mid", "bot", "sup"]
LCK_TEAMS = [f"oe:team:lck{i:02d}" for i in range(10)]


def game_rows(
    gid: str,
    league: str = "LCK",
    year: int = 2025,
    blue: str = "oe:team:lck00",
    red: str = "oe:team:lck01",
    blue_wins: bool = True,
    patch: str = "15.01",
    date: str = "2025-03-01 08:00:00",
) -> list[dict[str, str]]:
    head = {
        "gameid": gid, "datacompleteness": "complete", "league": league, "year": str(year), "split": "Spring",
        "playoffs": "0", "date": date, "game": "1", "patch": patch, "gamelength": "1800",
    }
    rows = []
    for pid in [*range(1, 11), 100, 200]:
        side = "Blue" if pid in (*range(1, 6), 100) else "Red"
        team = blue if side == "Blue" else red
        win = blue_wins == (side == "Blue")
        r = {
            **head, "participantid": str(pid), "side": side, "teamid": team, "teamname": f"Team {team[-2:]}",
            "result": "1" if win else "0", "kills": "3", "deaths": "2", "assists": "5", "firstblood": "0",
            "dragons": "2", "ban1": "Ahri", "ban2": "None", "pick1": "", "team kpm": "0.4", "goldat10": "3200.0",
        }
        if pid >= 100:
            r.update({"position": "team", "playername": "", "playerid": "", "champion": "", "pick1": "Ornn", "pick2": "Ahri"})
        else:
            r.update({"position": POSITIONS[(pid - 1) % 5], "playername": f"Handle{pid}", "playerid": f"oe:player:{gid}{pid}",
                      "champion": "Ornn"})
        rows.append(r)
    return rows


def scope_rows() -> list[tuple[int, dict[str, str]]]:
    """Ten LCK teams plus out-of-scope games; the first file year is 2025."""
    rows: list[tuple[int, dict[str, str]]] = []
    for i in range(5):
        for r in game_rows(f"g_lck{i}", blue=LCK_TEAMS[2 * i], red=LCK_TEAMS[2 * i + 1]):
            rows.append((2025, r))
    return rows
