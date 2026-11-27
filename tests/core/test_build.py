import datetime as dt

import pyarrow.parquet as pq
import pytest
from core_synthetic import N_GAMES, build_tree, champ_name, game_champs, spec

from c9data.core import tables as T
from c9data.core.build import CoreBuildError, build_core
from c9data.sources.grid import tables as grid_tables
from c9data.sources.leaguepedia import tables as lp_tables
from c9data.sources.oracles_elixir import tables as oe_tables
from c9data.tables import write_table


def rows(processed, name):
    return pq.read_table(processed / "core" / f"{name}.parquet").to_pylist()


@pytest.fixture
def processed(tmp_path):
    p = tmp_path / "processed"
    build_tree(p)
    return p


def test_core_games_one_row_per_leaguepedia_game(processed):
    res = build_core(processed)
    games = {g["game_id"]: g for g in rows(processed, "core_games")}
    assert len(games) == N_GAMES == res.counts["core_games"]
    g = games["lpg0"]
    assert (g["gptilt_game_id"], g["oe_game_id"], g["riot_platform_game_id"]) == ("lpg0", "RIOT_0", "RIOT_0")
    assert (g["blue_team_key"], g["red_team_key"]) == ("oe:team:0", "oe:team:1")
    assert (g["winner_side"], g["winner_team_key"]) == ("blue", "oe:team:0")
    assert games["lpg1"]["winner_team_key"] == "oe:team:3"
    assert (g["patch"], g["patch_major"], g["patch_minor"]) == ("15.1", 15, 1)
    assert g["is_lck"] is True and g["league"] == "LoL Champions Korea"


def test_grid_match_is_nearest_start_time_and_flags(processed):
    res = build_core(processed)
    g = {x["game_id"]: x for x in rows(processed, "core_games")}
    assert res.stats["grid_matched"] == N_GAMES - 1 and res.stats["grid_games_with_several_candidates"] == 0
    assert g["lpg0"]["grid_game_id"] == "gg0" and g["lpg0"]["grid_time_delta_s"] == pytest.approx(-30.0)
    assert g["lpg4"]["grid_game_id"] is None and g["lpg4"]["grid_picks_agree"] is None
    assert [g[f"lpg{i}"]["grid_picks_agree"] for i in range(4)] == [True, False, True, True]
    assert [g[f"lpg{i}"]["grid_winner_agree"] for i in range(4)] == [True, True, False, True]
    assert [g[f"lpg{i}"]["grid_series_valid"] for i in range(4)] == [True, True, True, False]


def test_grid_join_is_one_to_one_nearest_wins(tmp_path):
    p = tmp_path / "processed"
    build_tree(p, extra_grid_games=0)
    rows_ = pq.read_table(p / "grid" / "grid_games.parquet").to_pylist()
    twin = dict(rows_[0], game_id="ggtwin", started_at=rows_[0]["started_at"] - dt.timedelta(seconds=25))
    write_table(spec(grid_tables, "grid_games"), rows_ + [twin], p / "grid")
    res = build_core(p)
    g = {x["game_id"]: x for x in rows(p, "core_games")}
    assert g["lpg0"]["grid_game_id"] == "ggtwin" and g["lpg0"]["grid_time_delta_s"] == pytest.approx(-5.0)
    ids = [x["grid_game_id"] for x in g.values() if x["grid_game_id"]]
    assert len(ids) == len(set(ids)) == res.stats["grid_matched"] == N_GAMES - 1
    assert res.stats["grid_candidate_pairs_dropped"] == 1 and res.stats["lp_games_with_several_candidates"] == 1


def test_grid_game_cannot_match_two_leaguepedia_games(tmp_path):
    p = tmp_path / "processed"
    build_tree(p, extra_grid_games=0)
    lp = pq.read_table(p / "leaguepedia" / "lp_games.parquet").to_pylist()
    by = {r["game_id"]: r for r in lp}
    # lpg1 now starts 20 s before gg0's start (nearer than lpg0's 30 s): both LP games are candidates for gg0
    by["lpg1"]["datetime_utc"] = by["lpg0"]["datetime_utc"] + dt.timedelta(seconds=10)
    write_table(spec(lp_tables, "lp_games"), lp, p / "leaguepedia")
    res = build_core(p)
    g = {x["game_id"]: x for x in rows(p, "core_games")}
    holders = [k for k, x in g.items() if x["grid_game_id"] == "gg0"]
    assert holders == ["lpg1"] and g["lpg0"]["grid_game_id"] is None
    ids = [x["grid_game_id"] for x in g.values() if x["grid_game_id"]]
    assert len(ids) == len(set(ids)) == res.stats["grid_matched"]
    assert res.stats["grid_games_with_several_candidates"] >= 1 and res.stats["grid_candidate_pairs_dropped"] >= 1


def test_grid_outside_window_does_not_match(tmp_path):
    p = tmp_path / "processed"
    build_tree(p, grid_deltas={0: 45.0, 1: -120.0, 2: 30.0, 3: -90.0})  # window is [-90, +30] s
    build_core(p)
    g = {x["game_id"]: x for x in rows(p, "core_games")}
    assert g["lpg0"]["grid_game_id"] is None and g["lpg1"]["grid_game_id"] is None
    assert g["lpg2"]["grid_game_id"] == "gg2" and g["lpg3"]["grid_game_id"] == "gg3"


def test_team_aliases_map_every_name_and_grid_id_to_one_key(processed):
    build_core(processed)
    al = {(r["source"], r["alias_kind"], r["alias"]): r["team_key"] for r in rows(processed, "core_team_aliases")}
    assert al[("leaguepedia", "name", "Team 0")] == al[("gptilt", "name", "Team 0")] == al[("oracles_elixir", "name", "Team 0")] == "oe:team:0"
    assert al[("grid", "name", "Team 0")] == "oe:team:0"  # trailing space stripped
    assert al[("grid", "id", "gt1")] == "oe:team:1"
    # games where picks or winner disagree never feed a GRID alias
    assert ("grid", "id", "gt3") not in al and ("grid", "id", "gt4") not in al
    teams = {t["team_key"]: t for t in rows(processed, "core_teams")}
    assert len(teams) == 10 and all(t["is_lck"] and t["n_games"] == 1 for t in teams.values())


def test_team_alias_conflict_raises(tmp_path):
    p = tmp_path / "processed"
    build_tree(p)
    t = pq.read_table(p / "oracles_elixir" / "oe_game_teams.parquet").to_pylist()
    for r in t:
        if r["game_id"] == "RIOT_1" and r["side"] == "Blue":
            r["team_name"] = "Team 0"  # one alias, two different OE team ids
    write_table(spec(oe_tables, "oe_game_teams"), t, p / "oracles_elixir")
    with pytest.raises(CoreBuildError, match="several team keys"):
        build_core(p)


def test_champions_exact_alias_and_casefold(tmp_path):
    p = tmp_path / "processed"
    build_tree(p, lp_champion_override={(0, 0): "champ15 "})  # casefolded, padded
    build_core(p)
    ch = rows(p, "core_champions")
    assert [c["champion_id"] for c in ch] == list(range(1, 21))  # standard only; the mode variant is excluded
    al = {(r["source"], r["alias"]): r for r in rows(p, "core_champion_aliases")}
    assert al[("leaguepedia", "champ15")]["match_kind"] == "casefold"
    assert al[("leaguepedia", "champ15")]["champion_id"] == 15
    assert al[("grid", champ_name(5))]["match_kind"] == "exact"
    assert ("cdragon", "variant") not in al


def test_unknown_champion_fails(tmp_path):
    p = tmp_path / "processed"
    build_tree(p, lp_champion_override={(1, 3): "Nobody"})
    with pytest.raises(CoreBuildError, match="Nobody"):
        build_core(p)


def test_missing_patch_fails_with_hint(tmp_path):
    p = tmp_path / "processed"
    build_tree(p, patches=("15.1",), game_patch="15.5")
    with pytest.raises(CoreBuildError, match=r"15\.5.*--patches"):
        build_core(p)


def test_patches_table(processed):
    build_core(processed)
    pa = {r["patch"]: r for r in rows(processed, "core_patches")}
    assert pa["15.1"]["n_games"] == N_GAMES and pa["15.1"]["cdragon_source_dir"] == "15.1"
    assert pa["15.5"]["n_games"] == 0 and pa["16.23"]["cdragon_source_dir"] == "latest"


def test_participants_join_on_game_side_champion(processed):
    build_core(processed)
    part = {(r["game_id"], r["side"], r["champion_id"]): r for r in rows(processed, "core_game_participants")}
    assert len(part) == 10 * N_GAMES
    cid = game_champs(0)[2]
    r = part[("lpg0", "blue", cid)]
    assert (r["lp_player_handle"], r["oe_player_handle"], r["oe_player_id"], r["grid_player_id"]) == ("Hdl0_2", "Hdl0_2", "oe:player:0_2", "gp0_2")
    assert r["team_key"] == "oe:team:0"
    # the game whose GRID picks differ loses only the swapped player's GRID id
    swapped = [x for x in rows(processed, "core_game_participants") if x["game_id"] == "lpg1" and x["grid_player_id"] is None]
    assert len(swapped) == 1
    assert all(x["grid_player_id"] is None for x in rows(processed, "core_game_participants") if x["game_id"] == "lpg4")


def test_without_grid_has_no_grid_column_or_table(processed):
    build_core(processed)
    assert "grid_game_id" in pq.read_schema(processed / "core" / "core_games.parquet").names
    import shutil

    shutil.rmtree(processed / "grid")
    build_core(processed, with_grid=False)  # overwrites the earlier GRID build
    for f in (processed / "core").glob("*.parquet"):
        assert not any(T.has_grid(c) for c in pq.read_schema(f).names), f.name
    assert {f.stem for f in (processed / "core").glob("*.parquet")} == {s.name for s in T.specs_for(with_grid=False)}
    assert rows(processed, "core_game_participants")[0].keys().isdisjoint({"grid_player_id"})


def test_without_grid_never_reads_grid(tmp_path):
    p = tmp_path / "processed"
    build_tree(p, grid=False)
    assert not (p / "grid").exists()
    res = build_core(p, with_grid=False)
    assert res.counts["core_games"] == N_GAMES and "grid_matched" not in res.stats


def test_no_player_crosswalk_skips_and_removes_stale_table(processed):
    build_core(processed)
    assert (processed / "core" / "core_game_participants.parquet").exists()
    res = build_core(processed, player_crosswalk=False)
    assert "core_game_participants" not in res.counts
    assert not (processed / "core" / "core_game_participants.parquet").exists()


def test_participant_columns_are_handles_and_ids_only():
    cols = T.PARTICIPANTS.column_names
    assert set(T.PARTICIPANTS.columns_of_kind("person_handle")) == {"lp_player_handle", "oe_player_handle"}
    assert not any(w in c for c in cols for w in ("name", "birth", "country", "puuid"))


def test_build_is_deterministic(processed):
    build_core(processed)
    first = {f.name: pq.read_table(f).to_pylist() for f in (processed / "core").glob("*.parquet")}
    build_core(processed)
    assert first == {f.name: pq.read_table(f).to_pylist() for f in (processed / "core").glob("*.parquet")}


def test_game_without_a_patch_is_null_not_a_crash(tmp_path):
    from c9data.core.validate import validate
    from c9data.registry import Context
    from c9data.sources.gptilt import tables as gp_tables
    from c9data.sources.leaguepedia import tables as lp_tables

    c9 = tmp_path / "c9"
    p = c9 / "processed"
    build_tree(p, flaws=False, extra_grid_games=0)
    for src, table, mod, fields in (
        ("leaguepedia", "lp_games", lp_tables, ("patch", "legacy_patch", "patch_canonical", "patch_major", "patch_minor")),
        ("gptilt", "gptilt_games", gp_tables, ("patch",)),
        ("oracles_elixir", "oe_games", oe_tables, ("patch_raw", "patch", "patch_major", "patch_minor")),
    ):
        key = "game_id"
        data = pq.read_table(p / src / f"{table}.parquet").to_pylist()
        for r in data:
            if r[key] in ("lpg0", "RIOT_0"):
                r.update({f: None for f in fields})
        write_table(spec(mod, table), data, p / src)
    build_core(p)
    g = {x["game_id"]: x for x in rows(p, "core_games")}
    assert g["lpg0"]["patch"] is None and g["lpg0"]["patch_major"] is None and g["lpg1"]["patch"] == "15.1"
    assert {r["patch"]: r["n_games"] for r in rows(p, "core_patches")}["15.1"] == N_GAMES - 1
    from c9data.core.duck import build_duckdb

    build_duckdb(c9)
    rep = validate(Context(c9, tmp_path / "stl", "core"))
    assert [c.name for c in rep.checks if not c.ok] == []
