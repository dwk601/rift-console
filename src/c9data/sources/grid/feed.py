"""Stream one GRID feed and collect, per feed session, the final full state and the extracted events.

Sessions split on ``grid-started-feed``. Draft events are replayed LIFO (a ``!picked``/``!banned``
event undoes the most recent action). No sequence-contiguity is assumed. Events carry the raw
facts; game filtering and cross-checks happen in :mod:`c9data.sources.grid.rows`.
"""

from __future__ import annotations

import functools
import json
import re
from collections import Counter
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import zstandard

STARTED_FEED = "grid-started-feed"
KILL_TYPES = frozenset({"player-killed-player", "team-killed-player", "game-killed-player"})
DRAFT_ADD = {"team-picked-character": "pick", "team-banned-character": "ban"}
DRAFT_UNDO = frozenset({"team-!picked-character", "team-!banned-character"})
STRUCT_RE = re.compile(r"^(player|team)-destroyed-(tower|fortifier|base)$")
OBJ_RE = re.compile(r"^(player|team)-completed-(slay[A-Za-z]*|destroyTurretPlate[A-Za-z]*)$")
GENERIC_DRAGON = "slayDragon"


class FeedError(ValueError):
    pass


def iter_lines(path: Path) -> Iterator[str]:
    """Stream decoded lines of a .jsonl.zst file (never loads the file whole)."""
    with zstandard.open(path, "rt", encoding="utf-8") as fh:
        yield from fh


@functools.lru_cache(maxsize=None)
def family(etype: str) -> str | None:
    """Extracted family of an event type ('kill', 'objective', 'plate', 'structure', 'draft'), or None.

    A ``!`` (rollback) event maps to the family of its positive form.
    """
    t = etype.replace("-!", "-")
    if t in KILL_TYPES:
        return "kill"
    if t in DRAFT_ADD:
        return "draft"
    if STRUCT_RE.match(t):
        return "structure"
    m = OBJ_RE.match(t)
    if m:
        return "plate" if m.group(2).startswith("destroyTurretPlate") else "objective"
    return None


@dataclass
class SessionData:
    index: int
    final_state: dict[str, Any] | None = None
    kills: list[dict[str, Any]] = field(default_factory=list)
    objectives: list[dict[str, Any]] = field(default_factory=list)
    structures: list[dict[str, Any]] = field(default_factory=list)
    drafts: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    counts: Counter = field(default_factory=Counter)
    n_envelopes: int = 0


def _where(e: dict[str, Any]) -> str:
    return f"event type {e.get('type')}"


def game_context(e: dict[str, Any]) -> tuple[str, float]:
    """(game id, clock seconds) from the event's partial state; anything else is an error."""
    games = (e.get("seriesState") or {}).get("games") or []
    if len(games) != 1:
        raise FeedError(f"{_where(e)}: partial state has {len(games)} games, expected exactly 1")
    g = games[0]
    gid = g.get("id")
    secs = (g.get("clock") or {}).get("currentSeconds")
    if not gid or secs is None:
        raise FeedError(f"{_where(e)}: partial state game has no id or clock")
    return str(gid), secs


def _pos(node: dict[str, Any] | None) -> tuple[float | None, float | None]:
    p = ((node or {}).get("state") or {}).get("game", {}).get("position") or {}
    return p.get("x"), p.get("y")


def _assists(actor: dict[str, Any]) -> list[str]:
    delta = actor.get("stateDelta") or {}
    for scope in ("game", "series"):
        lst = (delta.get(scope) or {}).get("killAssistsReceivedFromPlayer")
        if lst:
            return [str(a["playerId"]) for a in lst if a.get("playerId")]
    return []


def _kill(e: dict[str, Any], env: dict[str, Any], gid: str, clock: float) -> dict[str, Any]:
    actor, target = e["actor"], e["target"]
    atype = actor["type"]
    astate = actor.get("state") or {}
    kx, ky = _pos(actor)
    vx, vy = _pos(target)
    return {
        "event_id": e["id"],
        "game_id": gid,
        "sequence_number": env.get("sequenceNumber"),
        "occurred_at": env.get("occurredAt"),
        "clock_seconds": clock,
        "killer_type": atype,
        "killer_player_id": actor["id"] if atype == "player" else None,
        "killer_team_id": actor["id"] if atype == "team" else astate.get("teamId") if atype == "player" else None,
        "victim_player_id": target["id"],
        "victim_team_id": (target.get("state") or {}).get("teamId"),
        "killer_x": kx,
        "killer_y": ky,
        "victim_x": vx,
        "victim_y": vy,
        "assist_player_ids": _assists(actor),
    }


def _actor_team(actor: dict[str, Any]) -> str | None:
    if actor["type"] == "team":
        return actor["id"]
    return (actor.get("state") or {}).get("teamId")


def _objective(e: dict[str, Any], env: dict[str, Any], gid: str, clock: float) -> dict[str, Any]:
    actor = e["actor"]
    x, y = _pos(actor) if actor["type"] == "player" else (None, None)
    return {
        "event_id": e["id"],
        "game_id": gid,
        "sequence_number": env.get("sequenceNumber"),
        "occurred_at": env.get("occurredAt"),
        "clock_seconds": clock,
        "objective_type": e["target"]["type"],
        "actor_type": actor["type"],
        "player_id": actor["id"] if actor["type"] == "player" else None,
        "team_id": _actor_team(actor),
        "x": x,
        "y": y,
    }


def _structure(e: dict[str, Any], env: dict[str, Any], gid: str, clock: float) -> dict[str, Any]:
    actor, target = e["actor"], e["target"]
    x, y = _pos(actor) if actor["type"] == "player" else (None, None)
    return {
        "event_id": e["id"],
        "game_id": gid,
        "sequence_number": env.get("sequenceNumber"),
        "occurred_at": env.get("occurredAt"),
        "clock_seconds": clock,
        "structure_type": target["type"],
        "structure_id": target.get("id"),
        "actor_type": actor["type"],
        "player_id": actor["id"] if actor["type"] == "player" else None,
        "team_id": _actor_team(actor),
        "x": x,
        "y": y,
    }


def _draft_delta(e: dict[str, Any], gid: str) -> dict[str, Any]:
    for g in (e.get("seriesStateDelta") or {}).get("games") or []:
        acts = g.get("draftActions") or []
        if acts and (g.get("id") in (None, gid)):
            if len(acts) != 1:
                raise FeedError(f"{_where(e)}: draft delta has {len(acts)} actions, expected 1")
            return acts[0]
    raise FeedError(f"{_where(e)}: no draft action in the delta")


def _draft_add(sess: SessionData, e: dict[str, Any], env: dict[str, Any], gid: str) -> None:
    act = _draft_delta(e, gid)
    target = e["target"]
    tstate = target.get("state") or {}
    drafter = act.get("drafter") or {}
    draftable = act.get("draftable") or {}
    sess.drafts.setdefault(gid, []).append(
        {
            "sequence_number": act["sequenceNumber"],
            "action_type": act.get("type") or DRAFT_ADD[e["type"]],
            "team_id": drafter.get("id") or e["actor"]["id"],
            "character_id": draftable.get("id") or target.get("id"),
            "character_name": draftable.get("name") or tstate.get("name"),
            "occurred_at": env.get("occurredAt"),
            "event_id": e["id"],
        }
    )


def _undo_game_id(e: dict[str, Any]) -> str:
    """Game id of a draft rollback: the delta's game (the state may already have dropped the game)."""
    games = (e.get("seriesStateDelta") or {}).get("games") or []
    if len(games) == 1 and games[0].get("id"):
        return str(games[0]["id"])
    return game_context(e)[0]


def _draft_undo(sess: SessionData, e: dict[str, Any]) -> None:
    gid = _undo_game_id(e)
    acts = next((g.get("draftActions") for g in (e["seriesStateDelta"].get("games") or []) if g.get("draftActions")), None)
    stack = sess.drafts.get(gid) or []
    if not stack:
        raise FeedError(f"{_where(e)}: draft undo on an empty draft")
    if acts:
        if len(acts) != 1:
            raise FeedError(f"{_where(e)}: draft undo delta has {len(acts)} actions, expected 1")
        if stack[-1]["sequence_number"] != acts[0]["sequenceNumber"]:
            raise FeedError(f"{_where(e)}: draft undo is not the most recent action (LIFO violated)")
    else:
        sess.counts["draft_undo_without_action_id"] += 1
    stack.pop()
    sess.counts["draft_undo"] += 1


def handle_event(sess: SessionData, e: dict[str, Any], env: dict[str, Any]) -> None:
    etype = e["type"]
    if e.get("includesFullState") and e.get("seriesState"):
        sess.final_state = e["seriesState"]
    fam = family(etype)
    if "-!" in etype:
        if etype in DRAFT_UNDO:
            _draft_undo(sess, e)
        elif fam is not None:
            raise FeedError(f"unexpected rollback event in extracted family {fam}: {etype}")
        else:
            sess.counts[f"bang:{etype}"] += 1
        return
    if fam is None:
        return
    gid, clock = game_context(e)
    if fam == "draft":
        _draft_add(sess, e, env, gid)
    elif fam == "kill":
        sess.kills.append(_kill(e, env, gid, clock))
    elif fam == "structure":
        sess.structures.append(_structure(e, env, gid, clock))
    else:
        if e["target"]["type"] == GENERIC_DRAGON:
            sess.counts["generic_slayDragon_dropped"] += 1
            return
        row = _objective(e, env, gid, clock)
        row["category"] = "plate" if fam == "plate" else "slay"
        sess.objectives.append(row)


def parse_feed(lines: Iterable[str]) -> list[SessionData]:
    """Parse JSONL envelopes into sessions (split on grid-started-feed)."""
    sessions: list[SessionData] = []
    cur = SessionData(index=1)
    for line in lines:
        line = line.strip()
        if not line:
            continue
        env = json.loads(line)
        events = env.get("events") or []
        if cur.n_envelopes and any(e.get("type") == STARTED_FEED for e in events):
            sessions.append(cur)
            cur = SessionData(index=len(sessions) + 1)
        cur.n_envelopes += 1
        for e in events:
            handle_event(cur, e, env)
    if cur.n_envelopes:
        sessions.append(cur)
    return sessions
