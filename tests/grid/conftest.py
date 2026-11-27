"""Synthetic GRID envelopes. Every id is invented and non-numeric, so nothing here can be a real id."""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from typing import Any

import pytest

SERIES = "series-x"
TEAM_A, TEAM_B = "team-a", "team-b"
PLAYERS = {TEAM_A: ["pa1", "pa2"], TEAM_B: ["pb1", "pb2"]}
CHARS = {"pa1": ("ch-1", "Alpha"), "pa2": ("ch-2", "Beta"), "pb1": ("ch-3", "Gamma"), "pb2": ("ch-4", "Delta")}
SIDES = {TEAM_A: "blue", TEAM_B: "red"}
TEAM_OF = {p: t for t, ps in PLAYERS.items() for p in ps}


class World:
    """Records the events of one feed session and derives the matching final state."""

    def __init__(self, series: str = SERIES) -> None:
        self.series = series
        self.lines: list[str] = []
        self.seq = 0
        self.kills: Counter = Counter()  # (game, player) -> n
        self.team_kills: Counter = Counter()
        self.objectives: Counter = Counter()  # (game, team, type) -> n
        self.structures: Counter = Counter()  # (game, team) -> n
        self.drafts: dict[str, list[tuple[int, str, str, str, str]]] = defaultdict(list)
        self.games: list[str] = []
        self.patch = "9.1"
        self.finished = True
        self.valid = True
        self.winner = TEAM_A
        self.names = {p: p.upper() for p in TEAM_OF}

    # --- envelope plumbing
    def raw(self, events: list[dict[str, Any]], at: str = "2000-01-01T00:00:00.000Z", seq: int | None = None) -> None:
        self.seq = (self.seq + 1) if seq is None else seq
        env = {"id": f"env-{self.seq}", "correlationId": "c", "occurredAt": at, "seriesId": self.series,
               "sequenceNumber": self.seq, "events": events}
        self.lines.append(json.dumps(env))

    def partial(self, gid: str | None, clock: float | None = 0.0, games: int = 1) -> dict[str, Any]:
        gs: list[dict[str, Any]] = []
        for i in range(games):
            g: dict[str, Any] = {"id": gid if i == 0 else f"{gid}-extra"}
            if clock is not None:
                g["clock"] = {"currentSeconds": clock}
            gs.append(g)
        return {"id": self.series, "games": gs}

    def event(self, etype: str, actor: dict, target: dict, state: dict, delta: dict | None = None, full: bool = False) -> dict:
        return {"id": f"ev-{etype}-{len(self.lines)}-{self.seq}", "type": etype, "actor": actor, "action": etype.split("-")[1],
                "target": target, "seriesState": state, "seriesStateDelta": delta or {}, "includesFullState": full}

    def started_feed(self) -> None:
        self.raw([{"id": "sf", "type": "grid-started-feed", "actor": {"type": "grid", "id": "g"}, "action": "started",
                   "target": {"type": "feed", "id": "f"}, "includesFullState": True}])

    # --- draft
    def _draft_event(self, etype: str, gid: str, act: dict, char: tuple[str, str], team: str, at: str) -> None:
        target = {"type": "character", "id": char[0], "state": {"id": char[0], "name": char[1]}}
        delta = {"id": self.series, "games": [{"id": gid, "draftActions": [act]}]}
        self.raw([self.event(etype, {"type": "team", "id": team, "state": {"id": team}}, target, self.partial(gid, 0), delta)], at)

    def draft(self, gid: str, kind: str, team: str, char: tuple[str, str], at: str = "2000-01-01T00:00:00.000Z") -> int:
        seq = len(self.drafts[gid]) + 1
        act = {"id": f"da-{seq}", "sequenceNumber": seq, "type": kind,
               "drafter": {"id": team, "type": "team"}, "draftable": {"id": char[0], "type": "character", "name": char[1]}}
        self.drafts[gid].append((seq, kind, team, char[0], char[1]))
        self._draft_event("team-picked-character" if kind == "pick" else "team-banned-character", gid, act, char, team, at)
        return seq

    def undo(self, gid: str, with_action: bool = True) -> None:
        seq, kind, team, cid, cname = self.drafts[gid].pop()
        act = {"id": f"da-{seq}", "sequenceNumber": seq, "type": kind}
        delta_game: dict[str, Any] = {"id": gid}
        if with_action:
            delta_game["draftActions"] = [act]
        etype = "team-!picked-character" if kind == "pick" else "team-!banned-character"
        target = {"type": "character", "id": cid, "state": {"id": cid, "name": cname}}
        self.raw([self.event(etype, {"type": "team", "id": team}, target, self.partial(gid, 0),
                             {"id": self.series, "games": [delta_game]})])

    # --- gameplay
    def kill(self, gid: str, clock: float, killer: str | None, victim: str, kind: str = "player", assists: tuple[str, ...] = (), seq: int | None = None) -> None:
        if kind == "player":
            actor = {"type": "player", "id": killer,
                     "state": {"id": killer, "teamId": TEAM_OF[killer], "game": {"position": {"x": 111.5, "y": 222.5}}},
                     "stateDelta": {"game": {"killAssistsReceivedFromPlayer": [{"playerId": a} for a in assists]}}}
            self.kills[(gid, killer)] += 1
            self.team_kills[(gid, TEAM_OF[killer])] += 1
        elif kind == "team":
            actor = {"type": "team", "id": killer, "state": {"id": killer}}
            self.team_kills[(gid, killer)] += 1
        else:
            actor = {"type": "game", "id": "game"}
        target = {"type": "player", "id": victim, "state": {"id": victim, "teamId": TEAM_OF[victim], "game": {"position": {"x": 333.5, "y": 444.5}}}}
        self.raw([self.event(f"{kind}-killed-player", actor, target, self.partial(gid, clock))], seq=seq)

    def objective(self, gid: str, clock: float, otype: str, by: str, kind: str = "player") -> None:
        team = TEAM_OF[by] if kind == "player" else by
        actor = ({"type": "player", "id": by, "state": {"id": by, "teamId": team, "game": {"position": {"x": 555.5, "y": 666.5}}}}
                 if kind == "player" else {"type": "team", "id": by, "state": {"id": by}})
        target = {"type": otype, "id": otype}
        self.raw([self.event(f"{kind}-completed-{otype}", actor, target, self.partial(gid, clock))])
        self.objectives[(gid, team, otype)] += 1  # the final state counts the generic slayDragon too

    def structure(self, gid: str, clock: float, stype: str, sid: str, by: str, kind: str = "player") -> None:
        team = TEAM_OF[by] if kind == "player" else by
        actor = ({"type": "player", "id": by, "state": {"id": by, "teamId": team, "game": {"position": {"x": 777.5, "y": 888.5}}}}
                 if kind == "player" else {"type": "team", "id": by, "state": {"id": by}})
        self.raw([self.event(f"{kind}-destroyed-{stype}", actor, {"type": stype, "id": sid}, self.partial(gid, clock))])
        self.structures[(gid, team)] += 1

    # --- final state
    def game_state(self, gid: str, number: int = 1, characterless: tuple[str, ...] = ()) -> dict[str, Any]:
        teams = []
        for t, ps in PLAYERS.items():
            players = []
            for p in ps:
                d: dict[str, Any] = {"id": p, "name": f"  {self.names[p]} ", "participationStatus": "active",
                                     "kills": self.kills[(gid, p)], "deaths": 1, "killAssistsGiven": 2}
                if p not in characterless:
                    d["character"] = {"id": CHARS[p][0], "name": CHARS[p][1]}
                players.append(d)
            teams.append({
                "id": t, "name": f"Team {t} ", "side": SIDES[t], "won": self.finished and t == self.winner,
                "kills": self.team_kills[(gid, t)], "structuresDestroyed": self.structures[(gid, t)],
                "objectives": [{"id": o, "type": o, "completionCount": n} for (g, tt, o), n in sorted(self.objectives.items()) if g == gid and tt == t],
                "players": players,
            })
        return {
            "id": gid, "sequenceNumber": number, "map": {"name": "Summoner's Rift"}, "titleVersion": {"name": self.patch},
            "started": True, "finished": self.finished, "startedAt": "2000-01-01T00:10:00.000Z",
            "clock": {"currentSeconds": 1200.5}, "duration": "PT20M0.5S", "teams": teams,
            "structures": [{"id": "blue-turret-top-1", "side": "blue"}, {"id": "red-turret-top-1", "side": "red"}],
            "draftActions": [{"id": f"da-{s}", "sequenceNumber": s, "type": k, "drafter": {"id": t, "type": "team"},
                              "draftable": {"id": c, "type": "character", "name": n}} for s, k, t, c, n in self.drafts[gid]],
        }

    def full_state(self, games: list[str] | None = None, **kw: Any) -> dict[str, Any]:
        gids = self.games if games is None else games
        return {
            "id": self.series, "format": "best-of-3", "started": True, "startedAt": "2000-01-01T00:00:00.000Z",
            "finished": True, "valid": self.valid,
            "teams": [{"id": t, "name": t, "score": 2 if t == self.winner else 0, "won": t == self.winner} for t in PLAYERS],
            "games": [self.game_state(g, i + 1, **kw) for i, g in enumerate(gids)],
        }

    def finish(self, games: list[str] | None = None, mutate=None, **kw: Any) -> None:
        state = self.full_state(games, **kw)
        if mutate:
            mutate(state)
        self.raw([{"id": "ef", "type": "series-ended-game", "actor": {"type": "series", "id": self.series}, "action": "ended",
                   "target": {"type": "game", "id": "x"}, "seriesState": state, "includesFullState": True}])

    def text(self) -> list[str]:
        return list(self.lines)


@pytest.fixture
def world() -> World:
    return World()


SERIES_ROW = {"series_id": SERIES, "event": "LCK - Test Cup 2000", "stage": "Groups",
              "scheduled_start": "2000-01-01T00:00:00Z", "teams": "Team A vs Team B", "file": "lol/events_x_grid.jsonl.zst"}


@pytest.fixture
def series_row() -> dict[str, str]:
    return dict(SERIES_ROW)
