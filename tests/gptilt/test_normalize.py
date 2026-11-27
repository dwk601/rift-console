import datetime as dt

import pytest
from gptilt_synthetic import game, tournament, world

from c9data.privacy import check_columns
from c9data.sources.gptilt import tables
from c9data.sources.gptilt.normalize import NormalizeError, normalize, parse_gamelength
from c9data.tables import write_table


def test_scope_and_team_filter():
    r = normalize(*world())
    assert {t["tournament_id"] for t in r.tournaments} == {"T_lck", "T_msi"}
    assert {m["match_id"] for m in r.matches} == {"M1", "M2"}
    assert {g["game_id"] for g in r.games} == {"G1", "G2"}
    s = r.stats
    assert (s["scope_games_before_team_filter"], s["scope_games"]) == (3, 2)
    assert (s["scope_matches_before_team_filter"], s["scope_matches"]) == (3, 2)


def test_team_filter_is_per_year():
    T, M, G = world()
    T.append(tournament("T_msi26", league="Mid-Season Invitational", region="International", year="2026"))
    G.append(game("G6", "M6", "T_msi26", "Alpha", "Gamma"))  # Alpha has no 2026 LCK games
    M.append(M[1] | {"match_id": "M6", "tournament": "T_msi26"})
    r = normalize(T, M, G)
    assert "G6" not in {g["game_id"] for g in r.games}
    assert "T_msi26" in {t["tournament_id"] for t in r.tournaments}


def test_casting_and_pick_ban_columns():
    g = {x["game_id"]: x for x in normalize(*world()).games}["G2"]
    assert g["game_number"] == 1 and g["gamelength_seconds"] == 31 * 60 + 7
    assert g["datetime_utc"] == dt.datetime(2025, 1, 20, 8, 30, tzinfo=dt.UTC)
    assert g["patch"] == "25.S1.2"
    assert [g[f"picks_blue_{i}"] for i in range(1, 6)] == list("ABCDE")
    assert g["bans_red_5"] is None and g["bans_red_4"] == "S"
    m = normalize(*world()).matches[0]
    assert (m["team1_score"], m["winner"], m["best_of"]) == (2, 1, 3)
    t = normalize(*world()).tournaments[0]
    assert t["year"] == 2025 and t["date_start"] == dt.date(2025, 1, 15) and t["split"] is None


def test_output_writes_through_write_table(tmp_path):
    r = normalize(*world())
    write_table(tables.TOURNAMENTS, r.tournaments, tmp_path)
    write_table(tables.MATCHES, r.matches, tmp_path)
    write_table(tables.GAMES, r.games, tmp_path)
    assert len(list(tmp_path.glob("*.parquet"))) == 3


def test_specs_pass_privacy_and_pick_ban_shape():
    for s in tables.specs():
        assert check_columns(s.column_names) == []
    assert len(tables.GAMES.columns_of_kind("champion")) == 20
    assert tables.GAMES.primary_key == ("game_id",)


def test_unknown_patch_shape_raises():
    T, M, G = world()
    G[0]["patch"] = "weird"
    with pytest.raises(ValueError):
        normalize(T, M, G)


def test_schema_drift_raises():
    T, M, G = world()
    T[0]["extra"] = "x"
    with pytest.raises(NormalizeError):
        normalize(T, M, G)


def test_wrong_pick_count_raises():
    T, M, G = world()
    G[0]["picks_blue"] = ["A"]
    with pytest.raises(NormalizeError):
        normalize(T, M, G)


@pytest.mark.parametrize("raw,secs", [("31:07", 1867), ("1:02:03", 3723), ("", None), (None, None)])
def test_gamelength(raw, secs):
    assert parse_gamelength(raw) == secs


def test_gamelength_bad_shape():
    with pytest.raises(NormalizeError):
        parse_gamelength("abc")
