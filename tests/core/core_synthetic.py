"""A hand-written synthetic ``processed`` tree: five LCK games on ten teams, invented ids only."""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

from c9data.sources.cdragon import tables as cd_tables
from c9data.sources.gptilt import tables as gp_tables
from c9data.sources.grid import tables as grid_tables
from c9data.sources.leaguepedia import tables as lp_tables
from c9data.sources.oracles_elixir import tables as oe_tables
from c9data.tables import TableSpec, write_table

UTC = dt.UTC
N_GAMES = 5
N_CHAMPS = 20
LCK = "LoL Champions Korea"
START = dt.datetime(2025, 3, 1, 9, 0, tzinfo=UTC)


def champ_name(i: int) -> str:
    return f"Champ{i:02d}"


def spec(mod, name: str) -> TableSpec:
    return next(s for s in mod.specs() if s.name == name)


def game_champs(i: int) -> list[int]:
    return [((i * 3 + j) % N_CHAMPS) + 1 for j in range(10)]  # ten distinct ids per game


def lp_dt(i: int) -> dt.datetime:
    return START + dt.timedelta(hours=3 * i)


def build_tree(
    processed: Path,
    *,
    patches: tuple[str, ...] = ("15.1", "15.5"),
    game_patch: str = "15.1",
    grid: bool = True,
    grid_deltas: dict[int, float] | None = None,
    extra_grid_games: int = 1,
    lp_champion_override: dict[tuple[int, int], str] | None = None,
    flaws: bool = True,
) -> None:
    """Write synthetic lp_*, gptilt_*, oe_*, cdragon_* (and grid_*) parquet tables under ``processed``."""
    g_raw = {"15.1": "25.S1.1", "15.5": "25.05"}[game_patch]
    lp_champion_override = lp_champion_override or {}

    tour = [{"overview_page": "T", "name": "Test Cup", "league": LCK, "region": "Korea", "year": 2025}]
    games, players, draft = [], [], []
    gp, oe_g, oe_t, oe_p = [], [], [], []
    for i in range(N_GAMES):
        gid, riot, oeid = f"lpg{i}", f"RIOT_{i}", f"RIOT_{i}"
        blue, red = f"Team {2 * i}", f"Team {2 * i + 1}"
        win = 1 + (i % 2)
        patch = parse_canonical(game_patch)
        games.append(
            {
                "game_id": gid, "match_id": f"m{i}", "overview_page": "T", "tournament": "Test Cup",
                "team1": blue, "team2": red, "win_team": blue if win == 1 else red,
                "datetime_utc": lp_dt(i), "winner": win, "patch": g_raw, "legacy_patch": game_patch,
                "patch_canonical": game_patch, "patch_major": patch[0], "patch_minor": patch[1],
                "n_game_in_match": 1, "riot_platform_game_id": riot,
            }
        )
        champs = game_champs(i)
        oe_g.append(
            {
                "game_id": oeid, "league": "LCK", "year": 2025, "playoffs": False, "game_date": lp_dt(i),
                "game_number": 1, "patch_raw": game_patch, "patch": game_patch, "patch_major": patch[0],
                "patch_minor": patch[1], "data_complete": True, "game_length_s": 1800,
                "blue_team_id": f"oe:team:{2 * i}", "red_team_id": f"oe:team:{2 * i + 1}",
                "winner_team_id": f"oe:team:{2 * i + win - 1}", "winner_side": "Blue" if win == 1 else "Red",
                "source_file_year": 2025,
            }
        )
        gprow = {
            "game_id": gid, "match_id": f"m{i}", "tournament": "T", "team_blue": blue, "team_red": red,
            "patch": g_raw, "winner": blue if win == 1 else red, "riot_game_id": riot,
        }
        for side, team_idx in (("Blue", 2 * i), ("Red", 2 * i + 1)):
            lside = side.lower()
            half = champs[:5] if side == "Blue" else champs[5:]
            oe_t.append(
                {
                    "game_id": oeid, "side": side, "team_id": f"oe:team:{team_idx}",
                    "team_name": blue if side == "Blue" else red, "win": (win == 1) == (side == "Blue"),
                    **{f"pick{k + 1}": champ_name(half[k]) for k in range(5)},
                    **{f"ban{k + 1}": champ_name((half[k] % N_CHAMPS) + 1) for k in range(5)},
                }
            )
            for k in range(5):
                gprow[f"picks_{lside}_{k + 1}"] = champ_name(half[k])
                gprow[f"bans_{lside}_{k + 1}"] = champ_name((half[k] % N_CHAMPS) + 1)
        gp.append(gprow)
        for j, cid in enumerate(champs):
            side_n = 1 if j < 5 else 2
            lp_name = lp_champion_override.get((i, j), champ_name(cid))
            players.append(
                {
                    "unique_line": f"ul{i}_{j}", "game_id": gid, "match_id": f"m{i}", "overview_page": "T",
                    "name": f"Hdl{i}_{j}", "champion": lp_name, "side": side_n, "role": f"r{j % 5}",
                    "team": blue if j < 5 else red,
                }
            )
            oe_p.append(
                {
                    "game_id": oeid, "participant_id": j + 1, "side": "Blue" if j < 5 else "Red",
                    "position": f"r{j % 5}", "player_id": f"oe:player:{i}_{j}", "player_handle": f"Hdl{i}_{j}",
                    "team_id": f"oe:team:{2 * i + (j >= 5)}", "team_name": blue if j < 5 else red,
                    "champion": champ_name(cid), "win": (win == 1) == (j < 5),
                }
            )
        draft.append({"game_id": gid, "side": 1, "action": "pick", "slot": 1, "champion": champ_name(champs[0])})
        draft.append({"game_id": gid, "side": 1, "action": "ban", "slot": 1, "champion": None})

    cd = []
    for p in patches + ("16.23",):
        major, minor = parse_canonical(p)
        for cid in range(1, N_CHAMPS + 1):
            cd.append(
                {
                    "patch": p, "patch_major": major, "patch_minor": minor,
                    "source_dir": "latest" if p == "16.23" else p, "id": cid,
                    "name": champ_name(cid), "alias": champ_name(cid).lower(), "is_standard": True,
                }
            )
        cd.append(  # a mode variant: never a standard champion
            {"patch": p, "patch_major": major, "patch_minor": minor,
             "source_dir": "latest" if p == "16.23" else p, "id": 60001, "name": champ_name(1), "alias": "variant", "is_standard": False}
        )

    def put(mod, name: str, rows: list[dict], src: str) -> None:
        write_table(spec(mod, name), rows, processed / src)

    put(lp_tables, "lp_games", games, "leaguepedia")
    put(lp_tables, "lp_tournaments", tour, "leaguepedia")
    put(lp_tables, "lp_game_players", players, "leaguepedia")
    put(lp_tables, "lp_draft_actions", draft, "leaguepedia")
    put(gp_tables, "gptilt_games", gp, "gptilt")
    put(oe_tables, "oe_games", oe_g, "oracles_elixir")
    put(oe_tables, "oe_game_teams", oe_t, "oracles_elixir")
    put(oe_tables, "oe_game_players", oe_p, "oracles_elixir")
    put(cd_tables, "cdragon_champions", cd, "cdragon")
    (processed / "gptilt" / "_source.json").write_text(json.dumps({"revision": "x" * 40}))
    (processed / "cdragon" / "_source.json").write_text(json.dumps({"latest_patch": "16.23"}))
    if grid:
        _grid(processed, games, players, champs_of=game_champs, deltas=grid_deltas or {}, extra=extra_grid_games, flaws=flaws)


def parse_canonical(p: str) -> tuple[int, int]:
    a, b = p.split(".")
    return int(a), int(b)


def _grid(processed: Path, games, players, *, champs_of, deltas: dict[int, float], extra: int, flaws: bool) -> None:
    gg, gt, gpl, gd = [], [], [], []
    for i in range(N_GAMES - 1):  # the last Leaguepedia game has no GRID game
        gid = f"gg{i}"
        started = lp_dt(i) - dt.timedelta(seconds=deltas.get(i, -30.0))  # delta = Leaguepedia start - GRID start
        win = games[i]["winner"]
        # i == 1: picks differ (one champion swapped); i == 2: winner disagrees; i == 3: series invalid
        winner_blue = (win == 1) if not (flaws and i == 2) else (win != 1)
        gg.append(
            {
                "game_id": gid, "series_id": f"gs{i // 2}", "session": 1, "game_number": 1, "patch": "15.1",
                "started_at": started, "finished": True, "winner_team_id": f"gt{2 * i}" if winner_blue else f"gt{2 * i + 1}",
                "blue_team_id": f"gt{2 * i}", "red_team_id": f"gt{2 * i + 1}", "series_valid": not (flaws and i == 3),
                "n_players_with_character": 10,
            }
        )
        for side, tid, nm in (("blue", f"gt{2 * i}", games[i]["team1"]), ("red", f"gt{2 * i + 1}", games[i]["team2"])):
            gt.append({"game_id": gid, "team_id": tid, "series_id": f"gs{i // 2}", "side": side, "team_name": nm + " ", "won": None})
        for j, cid in enumerate(champs_of(i)):
            name = champ_name(cid) if not (flaws and i == 1 and j == 0) else champ_name(N_CHAMPS)
            gpl.append(
                {
                    "game_id": gid, "player_id": f"gp{i}_{j}", "series_id": f"gs{i // 2}",
                    "team_id": f"gt{2 * i + (j >= 5)}", "side": "blue" if j < 5 else "red",
                    "player_name": f"Hdl{i}_{j}", "character_name": name,
                }
            )
        gd.append({"game_id": gid, "sequence_number": 1, "series_id": f"gs{i // 2}", "character_name": champ_name(champs_of(i)[0])})
    for k in range(extra):  # a GRID game far from every Leaguepedia game
        gg.append(
            {"game_id": f"ggx{k}", "series_id": "gsx", "patch": "15.1", "started_at": START - dt.timedelta(days=30 + k),
             "finished": True, "series_valid": True, "n_players_with_character": 10}
        )

    def put(name: str, rows: list[dict]) -> None:
        write_table(spec(grid_tables, name), rows, processed / "grid")

    put("grid_games", gg)
    put("grid_game_teams", gt)
    put("grid_game_players", gpl)
    put("grid_draft_actions", gd)
