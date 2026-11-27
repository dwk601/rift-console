import pytest

from c9data.sources.grid.feed import FeedError, family, parse_feed
from c9data.sources.grid.rows import build_series_rows, duration_seconds

G1, G2 = "game-1", "game-2"
A, B = "team-a", "team-b"


def build(world, series_row):
    return build_series_rows(series_row, parse_feed(world.text()))


def test_family_mapping():
    assert family("player-killed-player") == "kill"
    assert family("team-killed-player") == "kill"
    assert family("player-killed-ATierNPC") is None
    assert family("player-completed-slayBaron") == "objective"
    assert family("team-completed-destroyTurretPlateTop") == "plate"
    assert family("player-destroyed-tower") == "structure"
    assert family("player-completed-destroyTower") is None  # duplicate of the destroyed-* event
    assert family("team-!picked-character") == "draft"
    assert family("player-!purchased-item") is None


def test_duration_parse():
    assert duration_seconds("PT20M0.5S") == pytest.approx(1200.5)
    assert duration_seconds("PT2H3M4.5S") == 7384.5
    assert duration_seconds(None) is None and duration_seconds("garbage") is None


def test_sessions_split_and_box_score_from_last_full_state(world, series_row):
    world.started_feed()
    world.games = [G1]
    world.kill(G1, 10, "pa1", "pb1")
    world.finish(mutate=lambda s: s["teams"][0].update(score=1))  # earlier full state
    world.kill(G1, 20, "pa1", "pb2", assists=("pa2",))
    world.finish()  # last full state of session 1
    world.started_feed()  # session 2: empty fragment, invalid
    world.raw([{"id": "e2", "type": "series-ended-game", "actor": {"type": "series", "id": "series-x"}, "action": "ended",
                "target": {"type": "game", "id": "x"}, "includesFullState": True,
                "seriesState": {"id": "series-x", "valid": False, "finished": False, "games": [], "teams": []}}], seq=1)
    sessions = parse_feed(world.text())
    assert [s.index for s in sessions] == [1, 2]
    assert sessions[0].final_state["games"][0]["teams"][0]["kills"] == 2
    rows = build_series_rows(series_row, sessions)
    assert [g["game_id"] for g in rows.games] == [G1]
    assert rows.games[0]["session"] == 1 and rows.games[0]["series_valid"] is True
    (s,) = rows.series
    assert s["n_sessions"] == 2 and s["n_games"] == 1 and s["series_valid"] is True
    assert s["series_winner_team_id"] == A
    assert rows.violations == []
    assert [k["n_assists"] for k in rows.kills] == [0, 1]
    assert rows.kills[1]["assist_player_ids"] == "pa2"


def test_game_players_only_with_character_and_names_stripped(world, series_row):
    world.games = [G1]
    world.finish(characterless=("pb2",))
    rows = build(world, series_row)
    assert sorted(p["player_id"] for p in rows.players) == ["pa1", "pa2", "pb1"]
    assert {p["player_name"] for p in rows.players} == {"PA1", "PA2", "PB1"}
    assert {t["team_name"] for t in rows.teams} == {"Team team-a", "Team team-b"}
    assert all(p["n_players_with_character"] == 3 for p in rows.players)
    assert rows.games[0]["n_players_with_character"] == 3
    assert rows.counts["players_without_character_skipped"] == 1
    g = rows.games[0]
    assert (g["patch"], g["patch_major"], g["patch_minor"], g["patch_raw"]) == ("9.1", 9, 1, "9.1")
    assert g["winner_team_id"] == A and g["blue_team_id"] == A and g["red_team_id"] == B
    assert g["duration_seconds"] == pytest.approx(1200.5)


def test_unfinished_game_has_no_winner_and_flags(world, series_row):
    world.games = [G1]
    world.finished = False
    world.valid = False
    world.finish()
    rows = build(world, series_row)
    g = rows.games[0]
    assert g["finished"] is False and g["winner_team_id"] is None and g["series_valid"] is False
    assert all(p["finished"] is False and p["series_valid"] is False for p in rows.players)


def test_draft_lifo_undo_equals_final(world, series_row):
    world.games = [G1]
    world.draft(G1, "ban", A, ("ch-9", "Omega"))
    world.draft(G1, "pick", A, ("ch-1", "Alpha"))
    world.draft(G1, "pick", B, ("ch-3", "Gamma"))
    world.undo(G1)  # undo Gamma
    world.draft(G1, "pick", B, ("ch-4", "Delta"))
    world.undo(G1, with_action=False)  # undo without action id (game removal style)
    world.draft(G1, "pick", B, ("ch-3", "Gamma"))
    world.finish()
    rows = build(world, series_row)
    assert [(d["sequence_number"], d["action_type"], d["character_name"]) for d in rows.drafts] == [
        (1, "ban", "Omega"), (2, "pick", "Alpha"), (3, "pick", "Gamma")]
    assert {d["side"] for d in rows.drafts} == {"blue", "red"}
    assert rows.violations == []
    assert rows.counts["draft_undo"] == 2


def test_draft_replay_mismatch_is_a_violation(world, series_row):
    world.games = [G1]
    world.draft(G1, "pick", A, ("ch-1", "Alpha"))
    world.finish(mutate=lambda s: s["games"][0]["draftActions"].clear())
    assert any("draft replay" in v for v in build(world, series_row).violations)


def test_draft_undo_not_lifo_is_an_error(world, series_row):
    world.games = [G1]
    world.draft(G1, "pick", A, ("ch-1", "Alpha"))
    world.draft(G1, "pick", B, ("ch-3", "Gamma"))
    world.drafts[G1].insert(0, world.drafts[G1].pop(1))  # undo will now name seq 1, but seq 2 is on top
    world.undo(G1)
    with pytest.raises(FeedError, match="LIFO"):
        parse_feed(world.text())


def test_events_for_games_absent_from_final_state_are_dropped(world, series_row):
    world.games = [G2]
    # draft restart: game 1 drafted, rolled back by series-!started-game, replayed as game 2
    world.draft(G1, "pick", A, ("ch-1", "Alpha"))
    world.kill(G1, 5, "pa1", "pb1")
    world.raw([{"id": "rb", "type": "series-!started-game", "actor": {"type": "series", "id": "series-x"}, "action": "!started",
                "target": {"type": "game", "id": G1}, "includesFullState": False}])
    world.draft(G2, "pick", A, ("ch-1", "Alpha"))
    world.kill(G2, 7, "pa2", "pb1")
    world.structure(G2, 9, "tower", "blue-turret-top-1", "pb1")
    world.finish()
    rows = build(world, series_row)
    assert {g["game_id"] for g in rows.games} == {G2}
    assert {k["game_id"] for k in rows.kills} == {G2} and len(rows.kills) == 1
    assert {d["game_id"] for d in rows.drafts} == {G2}
    assert rows.counts["dropped_kill_not_in_final_state"] == 1
    assert rows.counts["dropped_draft_not_in_final_state"] == 1
    assert rows.violations == []


def test_bang_events(world, series_row):
    world.games = [G1]
    world.raw([{"id": "p", "type": "player-!purchased-item", "actor": {"type": "player", "id": "pa1"}, "action": "!purchased",
                "target": {"type": "item", "id": "i"}, "seriesState": world.partial(G1, 1), "includesFullState": False}])
    world.finish()
    rows = build(world, series_row)
    assert rows.counts["bang:player-!purchased-item"] == 1  # counted, not extracted
    bad = type(world)()
    bad.games = [G1]
    bad.raw([{"id": "k", "type": "player-!killed-player", "actor": {"type": "player", "id": "pa1"}, "action": "!killed",
              "target": {"type": "player", "id": "pb1"}, "seriesState": bad.partial(G1, 1), "includesFullState": False}])
    with pytest.raises(FeedError, match="rollback"):
        parse_feed(bad.text())


def test_kill_properties(world, series_row):
    world.games = [G1]
    world.kill(G1, 10, "pa1", "pb1", assists=("pa2",))
    world.kill(G1, 11, "pb1", "pa1")
    world.kill(G1, 12, A, "pb2", kind="team")  # team kill: team total only
    world.kill(G1, 13, None, "pa2", kind="game")  # no killer
    world.kill(G1, 14, "pa1", "pb2", seq=987654)  # sequence gaps are fine
    world.finish()
    rows = build(world, series_row)
    assert rows.violations == []
    by = {k["killer_type"] for k in rows.kills}
    assert by == {"player", "team", "game"}
    team = next(t for t in rows.teams if t["team_id"] == A)
    assert team["kills"] == 3
    k = next(k for k in rows.kills if k["killer_type"] == "player")
    assert (k["killer_x"], k["killer_y"], k["victim_x"], k["victim_y"], k["clock_seconds"]) == (111.5, 222.5, 333.5, 444.5, 10)
    assert k["killer_team_id"] == A and k["victim_team_id"] == B


def test_kill_mismatch_is_a_violation(world, series_row):
    world.games = [G1]
    world.kill(G1, 10, "pa1", "pb1")
    world.finish(mutate=lambda s: s["games"][0]["teams"][0]["players"][0].update(kills=5))
    v = build(world, series_row).violations
    assert any("player kill events" in x for x in v)
    w2 = type(world)()
    w2.games = [G1]
    w2.kill(G1, 10, "pa1", "pb1")
    w2.finish(mutate=lambda s: s["games"][0]["teams"][0].update(kills=0))
    assert any("team kill events" in x for x in build(w2, series_row).violations)


def test_objectives_slay_and_plate_union(world, series_row):
    world.games = [G1]
    world.objective(G1, 100.5, "slayBaron", "pa1")
    world.objective(G1, 200.5, "slayDragon", "pa1")  # generic: dropped
    world.objective(G1, 200.5, "slayInfernalDrake", "pa1")
    world.objective(G1, 300.5, "destroyTurretPlateTop", "pb1")  # player prefix
    world.objective(G1, 301.5, "destroyTurretPlateTop", B, kind="team")  # team prefix: union, not either/or
    world.objective(G1, 400.5, "slayRiftHerald", A, kind="team")
    world.finish()
    rows = build(world, series_row)
    assert rows.violations == []
    cats = sorted((o["category"], o["objective_type"], o["actor_type"]) for o in rows.objectives)
    assert cats == [("plate", "destroyTurretPlateTop", "player"), ("plate", "destroyTurretPlateTop", "team"),
                    ("slay", "slayBaron", "player"), ("slay", "slayInfernalDrake", "player"), ("slay", "slayRiftHerald", "team")]
    assert rows.counts["generic_slayDragon_dropped"] == 1
    team_row = next(o for o in rows.objectives if o["actor_type"] == "team")
    assert team_row["player_id"] is None and team_row["x"] is None


def test_objective_count_mismatch_is_a_violation(world, series_row):
    world.games = [G1]
    world.objective(G1, 100.5, "slayBaron", "pa1")

    def bump(s):
        s["games"][0]["teams"][0]["objectives"][0]["completionCount"] = 2

    world.finish(mutate=bump)
    assert any("slay rows" in v for v in build(world, series_row).violations)
    w2 = type(world)()
    w2.games = [G1]
    w2.objective(G1, 300.5, "destroyTurretPlateBot", "pa1")
    w2.finish(mutate=lambda s: s["games"][0]["teams"][0]["objectives"].clear())
    assert any("plate rows" in v for v in build(w2, series_row).violations)


@pytest.mark.parametrize("otype,label", [("slayBaron", "slay rows"), ("destroyTurretPlateBot", "plate rows")])
def test_final_completion_count_without_any_event_is_a_violation(world, series_row, otype, label):
    world.games = [G1]
    world.finish(mutate=lambda s: s["games"][0]["teams"][0]["objectives"].append(
        {"id": otype, "type": otype, "completionCount": 1}))
    rows = build(world, series_row)
    assert rows.objectives == []
    assert any(label in v for v in rows.violations)


def test_structures(world, series_row):
    world.games = [G1]
    world.structure(G1, 500.5, "tower", "blue-turret-top-1", "pb1")
    world.structure(G1, 600.5, "base", "red-nexus", "pa1")
    world.structure(G1, 650.5, "fortifier", "red-turret-top-1", A, kind="team")
    world.finish()
    rows = build(world, series_row)
    assert rows.violations == []
    assert sorted((s["structure_type"], s["structure_side"], s["team_id"]) for s in rows.structures) == [
        ("base", "red", A), ("fortifier", "red", A), ("tower", "blue", B)]
    w2 = type(world)()
    w2.games = [G1]
    w2.structure(G1, 500.5, "tower", "blue-turret-top-1", "pb1")
    w2.finish(mutate=lambda s: s["games"][0]["teams"][1].update(structuresDestroyed=2))
    assert any("structure rows" in v for v in build(w2, series_row).violations)


@pytest.mark.parametrize("games,clock", [(2, 10.0), (1, None)])
def test_extracted_event_needs_exactly_one_game_with_a_clock(world, games, clock):
    world.games = [G1]
    actor = {"type": "player", "id": "pa1", "state": {"id": "pa1", "teamId": A}}
    target = {"type": "player", "id": "pb1", "state": {"id": "pb1", "teamId": B}}
    world.raw([world.event("player-killed-player", actor, target, world.partial(G1, clock, games=games))])
    with pytest.raises(FeedError, match="expected exactly 1|no id or clock"):
        parse_feed(world.text())


def test_state_without_games_for_event_is_an_error(world):
    actor = {"type": "player", "id": "pa1", "state": {"id": "pa1", "teamId": A}}
    target = {"type": "player", "id": "pb1", "state": {"id": "pb1", "teamId": B}}
    world.raw([world.event("player-killed-player", actor, target, {"id": "series-x", "games": []})])
    with pytest.raises(FeedError):
        parse_feed(world.text())


def test_feed_without_full_state_is_an_error(world, series_row):
    world.games = [G1]
    world.kill(G1, 1, "pa1", "pb1")
    with pytest.raises(FeedError, match="no full series state"):
        build(world, series_row)


def test_series_id_mismatch_is_an_error(world, series_row):
    world.games = [G1]
    world.finish()
    series_row["series_id"] = "another-series"
    with pytest.raises(FeedError, match="series id"):
        build(world, series_row)


def test_game_resent_in_two_sessions_is_emitted_once_from_the_last(world, series_row):
    world.started_feed()
    world.games = [G1, G2]
    world.kill(G1, 10, "pa1", "pb1")
    world.kill(G2, 10, "pb1", "pa1")
    world.finish()
    second = type(world)()
    second.patch = "9.2"
    second.started_feed()
    second.games = [G1]
    second.kill(G1, 10, "pa1", "pb1")
    second.finish()
    rows = build_series_rows(series_row, parse_feed(world.text() + second.text()))
    by_id = {g["game_id"]: g for g in rows.games}
    assert sorted(by_id) == [G1, G2] and len(rows.games) == 2
    assert (by_id[G1]["session"], by_id[G1]["patch"]) == (2, "9.2")
    assert by_id[G2]["session"] == 1
    assert [k["game_id"] for k in rows.kills].count(G1) == 1
    assert len([t for t in rows.teams if t["game_id"] == G1]) == 2
    assert len([p for p in rows.players if p["game_id"] == G1]) == 4
    assert rows.violations == []
    assert rows.series[0]["n_games"] == 2 and rows.counts["games_superseded_by_later_session"] == 1
