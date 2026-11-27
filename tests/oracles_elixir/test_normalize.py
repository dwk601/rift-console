import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))

from c9data.sources.oracles_elixir import normalize
from c9data.sources.oracles_elixir.normalize import NormalizeError, normalize as run_normalize
from oe_helpers import LCK_TEAMS, game_rows


def _base_games():
    rows = []
    for i in range(5):
        rows += game_rows(f"g_lck{i}", blue=LCK_TEAMS[2 * i], red=LCK_TEAMS[2 * i + 1])
    return rows


def _run(extra=(), file_year=2025):
    return run_normalize([(file_year, _base_games() + list(extra))])


def test_scope_lck_and_international_with_lck_team():
    extra = (
        game_rows("g_msi_in", league="MSI", blue=LCK_TEAMS[0], red="oe:team:foreign1")
        + game_rows("g_msi_out", league="MSI", blue="oe:team:foreign1", red="oe:team:foreign2")
        + game_rows("g_other", league="LEC", blue=LCK_TEAMS[0], red="oe:team:foreign1")
        + game_rows("g_academy", league="LCKC", blue=LCK_TEAMS[0], red="oe:team:foreign1")
        + game_rows("g_old", year=2024, date="2024-03-01 08:00:00")
        + game_rows("g_next", year=2027, date="2027-03-01 08:00:00")
    )
    tables, stats = _run(extra)
    ids = {g["game_id"] for g in tables["oe_games"]}
    assert ids == {f"g_lck{i}" for i in range(5)} | {"g_msi_in"}
    assert len(tables["oe_game_teams"]) == 2 * len(ids)
    assert len(tables["oe_game_players"]) == 10 * len(ids)
    assert stats.lck_team_ids == 10


def test_year_filter_uses_row_year_not_file():
    # a 2026 game sitting in the "2025" file, and a 2025 game in the "2026" file, both kept by row year
    extra = game_rows("g_2026", year=2026, date="2026-02-01 08:00:00", blue=LCK_TEAMS[0], red=LCK_TEAMS[1])
    tables, _ = run_normalize([(2025, _base_games() + extra)])
    g = {x["game_id"]: x for x in tables["oe_games"]}
    assert g["g_2026"]["year"] == 2026 and g["g_2026"]["source_file_year"] == 2025


def test_identical_duplicates_across_files_dropped():
    rows = _base_games()
    tables, stats = run_normalize([(2025, rows), (2026, [dict(r) for r in rows])])
    assert len(tables["oe_games"]) == 5
    assert stats.duplicate_keys == 60 and stats.duplicate_conflicts == 0
    assert {g["source_file_year"] for g in tables["oe_games"]} == {2025}


def test_conflicting_duplicates_fail():
    rows = _base_games()
    changed = [dict(r) for r in rows]
    changed[0]["kills"] = "99"
    with pytest.raises(NormalizeError, match="differ"):
        run_normalize([(2025, rows), (2026, changed)])


def test_not_exactly_twelve_rows_fails():
    rows = _base_games()
    rows.pop()
    with pytest.raises(NormalizeError, match="expected 12"):
        run_normalize([(2025, rows)])


def test_extra_row_fails():
    rows = _base_games() + [dict(game_rows("g_lck0")[0], participantid="11")]
    with pytest.raises(NormalizeError, match="expected 12"):
        run_normalize([(2025, rows)])


def test_null_team_or_player_id_fails():
    rows = _base_games()
    rows[0]["playerid"] = ""
    with pytest.raises(NormalizeError, match="null playerid"):
        run_normalize([(2025, rows)])
    rows = _base_games()
    rows[11]["teamid"] = ""
    with pytest.raises(NormalizeError):
        run_normalize([(2025, rows)])


def test_scope_uses_the_lck_teams_present_in_the_input():
    tables, stats = run_normalize([(2025, game_rows("g"))])
    assert stats.lck_team_ids == 2 and len(tables["oe_games"]) == 1


def test_one_winner_required():
    rows = _base_games()
    for r in rows[:12]:
        r["result"] = "1"
    with pytest.raises(NormalizeError, match="exactly one winner"):
        run_normalize([(2025, rows)])


def test_game_level_fields_must_agree():
    rows = _base_games()
    rows[3]["patch"] = "15.02"
    with pytest.raises(NormalizeError, match="patch differs"):
        run_normalize([(2025, rows)])


def test_values_and_patch():
    tables, _ = _run()
    g = tables["oe_games"][0]
    assert (g["patch_raw"], g["patch"], g["patch_major"], g["patch_minor"]) == ("15.01", "15.1", 15, 1)
    assert g["winner_side"] == "Blue" and g["winner_team_id"] == g["blue_team_id"]
    assert g["data_complete"] is True and g["game_length_s"] == 1800
    t = tables["oe_game_teams"][0]
    assert t["side"] == "Blue" and t["win"] is True and t["kills"] == 3 and t["team_kpm"] == 0.4
    assert t["ban1"] == "Ahri" and t["ban2"] is None and t["pick1"] == "Ornn" and t["goldat10"] == 3200
    assert t["dragons_unknown"] is None
    p = tables["oe_game_players"][0]
    assert p["participant_id"] == 1 and p["position"] == "top" and p["player_handle"] == "Handle1" and p["win"] is True


def test_unknown_patch_shape_raises():
    rows = _base_games()
    for r in rows[:12]:
        r["patch"] = "weird"
    with pytest.raises(ValueError):
        run_normalize([(2025, rows)])


def test_parse_value_strict():
    assert normalize.parse_value("12.0", "int", "c") == 12
    assert normalize.parse_value("", "int", "c") is None
    assert normalize.parse_value("1", "bool", "c") is True
    for dtype, bad in (("int", "1.5"), ("bool", "2"), ("float", "abc")):
        with pytest.raises(NormalizeError):
            normalize.parse_value(bad, dtype, "c")
