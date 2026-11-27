import datetime as dt
import json

import pyarrow.parquet as pq
import pytest

from c9data import privacy
from c9data.http import CacheMiss
from c9data.paths import Paths
from c9data.registry import Context
from c9data.sources.leaguepedia import fetch, tables
from c9data.sources.leaguepedia import validate as lp_validate
from c9data.sources.leaguepedia.normalize import normalize, to_bool, to_int, to_ts

NOW = lambda: dt.datetime(2026, 1, 2, 3, 4, 5, tzinfo=dt.UTC)  # noqa: E731
QUERIES = 10  # 5 aggregate counts + one page per table


def paths_for(tmp_path):
    return Paths(tmp_path / "repo", tmp_path / "c9", tmp_path / "stl")


def run(tmp_path, clock, transport, **kw):
    return fetch.run(paths_for(tmp_path), transport=transport, clock=clock, sleep=clock.sleep, now=NOW, **kw)


def ctx(tmp_path):
    return Context(tmp_path / "c9", tmp_path / "stl", "leaguepedia")


def source_json(tmp_path):
    return json.loads((paths_for(tmp_path).processed("leaguepedia") / "_source.json").read_text())


def test_normalize_filters_to_lck_teams(synthetic):
    nz = normalize(synthetic)
    assert [g["game_id"] for g in nz.games] == ["G1", "G2"]
    assert [m["match_id"] for m in nz.matches] == ["M1", "M2"]
    assert len(nz.players) == 20 and {p["game_id"] for p in nz.players} == {"G1", "G2"}
    assert len(nz.draft) == 40 and nz.orphan_pick_bans == ["pb-G9"]
    assert nz.dropped == {"matches": 1, "games": 1, "players": 10}


def test_normalize_patch_champions_and_draft(synthetic):
    nz = normalize(synthetic)
    g1, g2 = nz.games
    assert (g1["patch_canonical"], g1["patch_major"], g1["patch_minor"]) == ("15.5", 15, 5)
    assert g2["patch_canonical"] == "15.2" == g2["legacy_patch"]
    d = [r for r in nz.draft if r["game_id"] == "G1"]
    assert len(d) == 20 and sum(r["action"] == "ban" for r in d) == 10
    missed = [r for r in d if r["action"] == "ban" and r["champion"] is None]
    assert [(r["pb_team_number"], r["side"], r["slot"]) for r in missed] == [(1, 2, 5)]
    assert all(r["role"] is None for r in d if r["action"] == "ban")


def picks_of(nz, game, side):
    return {r["champion"] for r in nz.draft if r["game_id"] == game and r["side"] == side and r["action"] == "pick"}


def test_draft_sides_follow_scoreboard_not_pick_ban_order(synthetic):
    nz = normalize(synthetic)
    for g in ("G1", "G2"):  # G1 mapped by team name, G2 by pick set (names differ)
        for side in (1, 2):
            assert picks_of(nz, g, side) == {f"{g}S{side}P{n}" for n in range(1, 6)}
            players = {p["champion"] for p in nz.players if p["game_id"] == g and p["side"] == side}
            assert players == picks_of(nz, g, side)
        assert {r["pb_team_number"] for r in nz.draft if r["game_id"] == g and r["side"] == 1} == {2}
    team = {(r["game_id"], r["side"]): r["team"] for r in nz.draft}
    assert team[("G1", 1)] == "Alpha Esports" and team[("G1", 2)] == "Beta Gaming" and team[("G2", 2)] == "Gamma Club"


def test_unswapped_row_keeps_order(synthetic):
    g1 = synthetic["picks_bans"][0]
    for n in range(1, 6):
        g1[f"team1_pick{n}"], g1[f"team2_pick{n}"] = f"G1S1P{n}", f"G1S2P{n}"
    g1["team1"], g1["team2"] = "Alpha Esports", "Beta Gaming"
    nz = normalize(synthetic)
    assert picks_of(nz, "G1", 1) == {f"G1S1P{n}" for n in range(1, 6)}
    assert {r["pb_team_number"] for r in nz.draft if r["game_id"] == "G1" and r["side"] == 1} == {1}


def test_unmappable_pick_ban_row_raises(synthetic):
    row = synthetic["picks_bans"][1]
    row["team1"], row["team2"] = "XXX", "YYY"
    for n in range(1, 6):
        row[f"team1_pick{n}"] = row[f"team2_pick{n}"] = f"unknown{n}"
    with pytest.raises(ValueError, match="cannot map"):
        normalize(synthetic)


def test_normalize_unknown_patch_shape_raises(synthetic):
    synthetic["games"][0]["patch"] = "weird"
    with pytest.raises(ValueError):
        normalize(synthetic)


def test_converters():
    assert to_int("") is None and to_int("7") == 7 and to_int("7.0") == 7
    assert to_bool("Yes") is True and to_bool("0") is False and to_bool("") is None
    assert to_ts("2025-03-16 08:00:00").tzinfo is not None
    with pytest.raises(ValueError):
        to_bool("maybe")


def test_run_writes_tables_and_validate_passes(tmp_path, clock, make_transport, synthetic):
    t = make_transport(synthetic)
    res = run(tmp_path, clock, t)
    assert res.requests == len(t.calls) == res.queries == QUERIES
    out = paths_for(tmp_path).processed("leaguepedia")
    for s in tables.specs():
        assert (out / f"{s.name}.parquet").is_file()
    src = source_json(tmp_path)
    assert src["aggregate_counts"] == src["raw_rows"] and src["orphan_pick_bans"] == ["pb-G9"]
    rep = lp_validate.validate(ctx(tmp_path))
    assert rep.ok, [c for c in rep.checks if not c.ok]


def test_validate_fails_on_parenthesised_handle_and_bad_patch(tmp_path, clock, make_transport, synthetic):
    synthetic["players"][0]["name"] = "Handle (Some Name)"
    synthetic["games"][0]["legacy_patch"] = "15.9"
    run(tmp_path, clock, make_transport(synthetic))
    bad = {c.name for c in lp_validate.validate(ctx(tmp_path)).checks if not c.ok}
    assert "lp_game_players.name: no 'Handle (Name)' cells" in bad
    assert "normalized patch equals LegacyPatch on every game" in bad


def test_validate_fails_when_draft_side_disagrees_with_scoreboard(tmp_path, clock, make_transport, synthetic):
    # a pick/ban row whose picks match neither scoreboard side cannot be mapped; a wrong scoreboard list is caught
    synthetic["games"][0]["team1_picks"] = "a,b,c,d,e"
    run(tmp_path, clock, make_transport(synthetic))
    bad = {c.name for c in lp_validate.validate(ctx(tmp_path)).checks if not c.ok}
    assert any("draft picks equal lp_games" in n for n in bad)


def test_validate_fails_on_missing_tables(tmp_path):
    assert not lp_validate.validate(ctx(tmp_path)).ok


def test_validate_rejects_retained_orphan_and_excess_queries(tmp_path, clock, make_transport, synthetic):
    run(tmp_path, clock, make_transport(synthetic))
    f = paths_for(tmp_path).processed("leaguepedia") / "_source.json"
    doc = json.loads(f.read_text())
    draft = pq.read_table(f.parent / "lp_draft_actions.parquet")
    doc["orphan_pick_bans"] = [draft["pb_unique_line"][0].as_py()]
    doc["cold_run_queries"] = 61
    f.write_text(json.dumps(doc))
    bad = {c.name for c in lp_validate.validate(ctx(tmp_path)).checks if not c.ok}
    assert bad == {"orphan pick/ban rows are excluded from draft actions", "cold run makes at most 60 requests excluding retries"}


def test_offline_replays_cache_with_zero_requests(tmp_path, clock, make_transport, synthetic):
    run(tmp_path, clock, make_transport(synthetic))
    prev = source_json(tmp_path)
    warm = make_transport(synthetic)
    res = run(tmp_path, clock, warm, offline=True)
    assert res.requests == 0 and res.cache_hits == res.queries == QUERIES and not warm.calls
    src = source_json(tmp_path)
    assert src["last_run"]["requests"] == 0 and src["fetched_at"] == prev["fetched_at"]


def test_offline_with_empty_cache_fails(tmp_path, clock, make_transport, synthetic):
    with pytest.raises(CacheMiss):
        run(tmp_path, clock, make_transport(synthetic), offline=True)


def test_second_online_run_uses_cache_and_refresh_refetches(tmp_path, clock, make_transport, synthetic):
    run(tmp_path, clock, make_transport(synthetic))
    assert run(tmp_path, clock, make_transport(synthetic)).requests == 0
    assert run(tmp_path, clock, make_transport(synthetic), refresh=True).requests == QUERIES
    assert (paths_for(tmp_path).cache("leaguepedia") / ".lock").exists()


def test_count_mismatch_is_fatal(tmp_path, clock, make_transport, synthetic):
    lie = {"cargoquery": [{"title": {"n": "99"}}]}
    with pytest.raises(RuntimeError, match="COUNT"):
        run(tmp_path, clock, make_transport(synthetic, script=[lie, {"cargoquery": []}]))


def test_specs_have_no_forbidden_column_names():
    for s in tables.specs():
        assert not privacy.check_columns(s.column_names)


def test_cli_rejects_offline_with_refresh():
    import importlib.util
    from pathlib import Path

    f = Path(__file__).resolve().parents[2] / "scripts" / "fetch_leaguepedia.py"
    spec = importlib.util.spec_from_file_location("fetch_script", f)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    with pytest.raises(SystemExit) as e:
        mod.main(["--offline", "--refresh"])
    assert e.value.code == 2


def test_offline_rebuild_without_processed_dir_dates_from_cache_not_now(tmp_path, clock, make_transport, synthetic):
    import os
    import shutil

    run(tmp_path, clock, make_transport(synthetic))
    p = paths_for(tmp_path)
    stamp = p.cache("leaguepedia") / ".last_request"
    old = dt.datetime(2020, 5, 6, 7, 8, 9, tzinfo=dt.UTC).timestamp()
    os.utime(stamp, (old, old))
    shutil.rmtree(p.processed("leaguepedia"))
    run(tmp_path, clock, make_transport(synthetic), offline=True)
    assert source_json(tmp_path)["fetched_at"] == "2020-05-06T07:08:09+00:00"
    # without the stamp the newest cache file's mtime is used
    shutil.rmtree(p.processed("leaguepedia"))
    stamp.unlink()
    for f in p.cache("leaguepedia").rglob("*.bin"):
        os.utime(f, (old, old))
    run(tmp_path, clock, make_transport(synthetic), offline=True)
    assert source_json(tmp_path)["fetched_at"] == "2020-05-06T07:08:09+00:00"
