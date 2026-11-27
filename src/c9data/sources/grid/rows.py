"""Turn parsed feed sessions into table rows and verify the extraction against the final state."""

from __future__ import annotations

import datetime as dt
import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from c9data.names import strip_name
from c9data.patch import parse_patch
from c9data.sources.grid.feed import FeedError, SessionData

_DURATION_RE = re.compile(r"^PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+(?:\.\d+)?)S)?$")
TABLE_KEYS = ("series", "games", "teams", "players", "drafts", "kills", "objectives", "structures")


@dataclass
class SeriesRows:
    series: list[dict[str, Any]] = field(default_factory=list)
    games: list[dict[str, Any]] = field(default_factory=list)
    teams: list[dict[str, Any]] = field(default_factory=list)
    players: list[dict[str, Any]] = field(default_factory=list)
    drafts: list[dict[str, Any]] = field(default_factory=list)
    kills: list[dict[str, Any]] = field(default_factory=list)
    objectives: list[dict[str, Any]] = field(default_factory=list)
    structures: list[dict[str, Any]] = field(default_factory=list)
    violations: list[str] = field(default_factory=list)
    counts: Counter = field(default_factory=Counter)


def ts(value: str | None) -> dt.datetime | None:
    if not value:
        return None
    d = dt.datetime.fromisoformat(value)
    return d if d.tzinfo else d.replace(tzinfo=dt.UTC)


def duration_seconds(iso: str | None) -> float | None:
    m = _DURATION_RE.match(iso or "")
    if not m or not any(m.groups()):
        return None
    h, mi, s = m.groups()
    return int(h or 0) * 3600 + int(mi or 0) * 60 + float(s or 0)


def _i(v: Any) -> int | None:
    return None if v is None else int(v)


def _f(v: Any) -> float | None:
    return None if v is None else float(v)


def _name(v: Any) -> str | None:
    if v is None:
        return None
    s = str(v).strip()
    return s or None


def _stats(o: dict[str, Any]) -> dict[str, Any]:
    return {
        "kills": _i(o.get("kills")),
        "deaths": _i(o.get("deaths")),
        "assists": _i(o.get("killAssistsGiven")),
        "structures_destroyed": _i(o.get("structuresDestroyed")),
        "net_worth": _f(o.get("netWorth")),
        "total_money_earned": _f(o.get("totalMoneyEarned")),
        "damage_dealt": _f(o.get("damageDealt")),
        "damage_taken": _f(o.get("damageTaken")),
        "vision_score": _f(o.get("visionScore")),
        "experience_points": _f(o.get("experiencePoints")),
        "first_kill": None if o.get("firstKill") is None else bool(o.get("firstKill")),
    }


def check_game(
    game: dict[str, Any],
    kills: list[dict[str, Any]],
    objectives: list[dict[str, Any]],
    structures: list[dict[str, Any]],
    draft_rows: list[dict[str, Any]],
) -> list[str]:
    """Properties tying extracted events to the final state of one game. Returns violations."""
    gid = game.get("id")
    bad: list[str] = []
    teams = game.get("teams") or []

    final_draft = [
        (a.get("sequenceNumber"), (a.get("drafter") or {}).get("id"), (a.get("draftable") or {}).get("id"))
        for a in game.get("draftActions") or []
    ]
    replay = [(r["sequence_number"], r["team_id"], r["character_id"]) for r in draft_rows]
    if sorted(final_draft, key=lambda t: t[0]) != sorted(replay, key=lambda t: t[0]):
        bad.append(f"draft replay differs from final draftActions (game {gid})")

    per_player = Counter(k["killer_player_id"] for k in kills if k["killer_type"] == "player")
    per_team = Counter(k["killer_team_id"] for k in kills if k["killer_type"] in ("player", "team"))
    roster = {p["id"] for t in teams for p in t.get("players") or []}
    for stray in set(per_player) - roster:
        bad.append(f"kill events by a player not in the game (game {gid})")
    for t in teams:
        if per_team.get(t["id"], 0) != (t.get("kills") or 0):
            bad.append(f"team kill events != final kills (game {gid})")
        for p in t.get("players") or []:
            if per_player.get(p["id"], 0) != (p.get("kills") or 0):
                bad.append(f"player kill events != final kills (game {gid})")

    got: Counter = Counter((o["category"], o["team_id"], o["objective_type"]) for o in objectives)
    want: Counter = Counter()
    for t in teams:
        for o in t.get("objectives") or []:
            typ = o.get("type") or ""
            cat = "plate" if typ.startswith("destroyTurretPlate") else "slay" if typ.startswith("slay") and typ != "slayDragon" else None
            if cat and o.get("completionCount"):
                want[(cat, t["id"], typ)] = int(o["completionCount"])
    for key in got.keys() | want.keys():
        if got.get(key, 0) != want.get(key, 0):
            bad.append(f"{key[0]} rows != final completionCount (game {gid})")

    s_got = Counter(s["team_id"] for s in structures)
    for t in teams:
        if s_got.get(t["id"], 0) != (t.get("structuresDestroyed") or 0):
            bad.append(f"structure rows != final structuresDestroyed (game {gid})")
    for stray in set(s_got) - {t["id"] for t in teams}:
        bad.append(f"structure rows for a team not in the game (game {gid})")
    return bad


def _game_rows(sid: str, sess: SessionData, fs: dict[str, Any], out: SeriesRows, owned: set[str]) -> None:
    """Rows for the games of this session's last full state that no later session's full state contains."""
    series_valid = bool(fs.get("valid"))
    series_teams = {t["id"]: t for t in fs.get("teams") or []}
    all_games = fs.get("games") or []
    gids = {g["id"] for g in all_games}
    games = [g for g in all_games if g["id"] in owned]
    out.counts["games_superseded_by_later_session"] += len(all_games) - len(games)

    def keep(rows: list[dict[str, Any]], what: str) -> dict[str, list[dict[str, Any]]]:
        by: dict[str, list[dict[str, Any]]] = {}
        for r in rows:
            if r["game_id"] in gids:
                by.setdefault(r["game_id"], []).append(r)
            else:
                out.counts[f"dropped_{what}_not_in_final_state"] += 1
        return by

    kills, objs, structs = keep(sess.kills, "kill"), keep(sess.objectives, "objective"), keep(sess.structures, "structure")
    for gid, stack in sess.drafts.items():
        if gid not in gids and stack:
            out.counts["dropped_draft_not_in_final_state"] += len(stack)

    for g in games:
        gid = g["id"]
        teams = g.get("teams") or []
        side_of = {t["id"]: t.get("side") for t in teams}
        n_char = sum(1 for t in teams for p in t.get("players") or [] if (p.get("character") or {}).get("id"))
        winners = [t["id"] for t in teams if t.get("won")]
        patch_raw = _name((g.get("titleVersion") or {}).get("name"))
        pp = parse_patch(patch_raw)
        finished = bool(g.get("finished"))
        dur = duration_seconds(g.get("duration"))
        if dur is None:
            dur = _f((g.get("clock") or {}).get("currentSeconds"))
        out.games.append(
            {
                "game_id": gid,
                "series_id": sid,
                "session": sess.index,
                "game_number": _i(g.get("sequenceNumber")),
                "map_name": _name((g.get("map") or {}).get("name")),
                "patch_raw": patch_raw,
                "patch": pp.canonical if pp else None,
                "patch_major": pp.major if pp else None,
                "patch_minor": pp.minor if pp else None,
                "started_at": ts(g.get("startedAt")),
                "duration_seconds": dur,
                "finished": finished,
                "winner_team_id": winners[0] if len(winners) == 1 else None,
                "blue_team_id": next((t["id"] for t in teams if t.get("side") == "blue"), None),
                "red_team_id": next((t["id"] for t in teams if t.get("side") == "red"), None),
                "series_valid": series_valid,
                "n_players_with_character": n_char,
            }
        )
        for t in teams:
            out.teams.append(
                {
                    "game_id": gid,
                    "team_id": t["id"],
                    "series_id": sid,
                    "side": t.get("side"),
                    "team_name": _name(t.get("name")),
                    "won": None if t.get("won") is None else bool(t["won"]),
                    "series_score": _i((series_teams.get(t["id"]) or {}).get("score")),
                    **_stats(t),
                }
            )
            for p in t.get("players") or []:
                ch = p.get("character") or {}
                if not ch.get("id"):
                    out.counts["players_without_character_skipped"] += 1
                    continue
                out.players.append(
                    {
                        "game_id": gid,
                        "player_id": p["id"],
                        "series_id": sid,
                        "team_id": t["id"],
                        "side": t.get("side"),
                        "player_name": _name(p.get("name")),
                        "character_id": ch["id"],
                        "character_name": strip_name(ch.get("name")),
                        "participation_status": _name(p.get("participationStatus")),
                        **_stats(p),
                        "finished": finished,
                        "series_valid": series_valid,
                        "n_players_with_character": n_char,
                    }
                )
        struct_side = {s.get("id"): s.get("side") for s in g.get("structures") or []}
        draft_rows = [
            {
                "game_id": gid,
                "series_id": sid,
                "side": side_of.get(r["team_id"]),
                "occurred_at": ts(r["occurred_at"]),
                **{k: r[k] for k in ("sequence_number", "action_type", "team_id", "character_id", "event_id")},
                "character_name": strip_name(r["character_name"]),
            }
            for r in sess.drafts.get(gid, [])
        ]
        out.drafts.extend(draft_rows)
        for k in kills.get(gid, []):
            out.kills.append(
                {**k, "series_id": sid, "occurred_at": ts(k["occurred_at"]), "n_assists": len(k["assist_player_ids"]),
                 "assist_player_ids": ",".join(k["assist_player_ids"])}
            )
        for o in objs.get(gid, []):
            out.objectives.append({**o, "series_id": sid, "occurred_at": ts(o["occurred_at"])})
        for s in structs.get(gid, []):
            side = struct_side.get(s["structure_id"]) or (str(s["structure_id"]).split("-", 1)[0] if s["structure_id"] else None)
            out.structures.append(
                {**s, "series_id": sid, "occurred_at": ts(s["occurred_at"]), "structure_side": side if side in ("blue", "red") else None}
            )
        out.violations += check_game(g, kills.get(gid, []), objs.get(gid, []), structs.get(gid, []), draft_rows)


def build_series_rows(series_row: dict[str, str], sessions: list[SessionData]) -> SeriesRows:
    """Rows for one series. Each session contributes games only from its own last full state."""
    sid = series_row["series_id"]
    out = SeriesRows()
    out.counts["sessions"] = len(sessions)
    # A game id re-sent in the full state of several sessions is emitted once, from the last such session.
    last_holder: dict[str, int] = {}
    for i, sess in enumerate(sessions):
        if sess.final_state is not None:
            for g in sess.final_state.get("games") or []:
                last_holder[g["id"]] = i
    for i, sess in enumerate(sessions):
        out.counts.update(sess.counts)
        fs = sess.final_state
        if fs is None:
            out.counts["sessions_without_full_state"] += 1
            continue
        if str(fs.get("id")) != sid:
            raise FeedError("feed series id does not match series.csv")
        _game_rows(sid, sess, fs, out, {gid for gid, j in last_holder.items() if j == i})
    with_state = [s for s in sessions if s.final_state is not None]
    if not with_state:
        raise FeedError("feed has no full series state")
    holders = [s for s in with_state if s.final_state.get("games")]
    fs = (holders or with_state)[-1].final_state
    winners = [t["id"] for t in fs.get("teams") or [] if t.get("won")]
    out.series.append(
        {
            "series_id": sid,
            "event": series_row.get("event"),
            "stage": series_row.get("stage"),
            "scheduled_start": ts(series_row.get("scheduled_start")),
            "teams_label": _name(series_row.get("teams")),
            "format": fs.get("format"),
            "series_started_at": ts(fs.get("startedAt")),
            "series_finished": bool(fs.get("finished")),
            "series_valid": bool(fs.get("valid")),
            "n_sessions": len(sessions),
            "n_games": len(last_holder),
            "series_winner_team_id": winners[0] if len(winners) == 1 else None,
        }
    )
    return out
