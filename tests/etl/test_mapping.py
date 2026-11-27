import pytest

from c9data.etl.mapping import MappingError, build_layout, postgres_type, route_row


def routed(layout, name, **row):
    return {
        storage.schema: dict(zip(storage.column_names, values, strict=True))
        for storage, values in route_row(layout.tables[name], row)
    }


def test_grid_crosswalk_storage_is_sparse_and_keyed_without_inference():
    layout = build_layout(with_grid=True)
    name = "core_games"
    rows = routed(layout, name, game_id="demo-lp-match", blue_team_name="Demo Blue", grid_picks_agree=False)
    assert rows["grid"] == {
        "game_id": "demo-lp-match",
        "grid_game_id": None,
        "grid_series_id": None,
        "grid_series_valid": None,
        "grid_picks_agree": False,
        "grid_winner_agree": None,
        "grid_time_delta_s": None,
    }
    assert "grid_game_id" not in rows["dataset"]
    assert rows["dataset"]["blue_team_name"] == "Demo Blue"
    assert rows["dataset"]["blue_team_key"] is None
    assert set(routed(layout, name, game_id="demo-unmatched", blue_team_name="Demo Blue")) == {"dataset"}

    participant = routed(layout, "core_game_participants", game_id="demo-lp-match", side="red",
                         champion_id=12, grid_player_id="demo-grid-player")
    assert participant["grid"] == {
        "game_id": "demo-lp-match", "side": "red", "champion_id": 12, "grid_player_id": "demo-grid-player",
    }


@pytest.mark.parametrize(("name", "alias"), [
    ("core_team_aliases", {"alias_kind": "name", "alias": "Demo Blue", "team_key": "demo-blue"}),
    ("core_team_aliases", {"alias_kind": "id", "alias": "demo-source-team", "team_key": "demo-blue"}),
    ("core_champion_aliases", {"alias": "Demo Champion", "champion_id": 12, "match_kind": "exact"}),
])
def test_alias_source_decides_storage(name, alias):
    full = build_layout(with_grid=True, player_crosswalk=False)
    no_grid = build_layout(with_grid=False, player_crosswalk=False)
    assert "core_game_participants" not in full.tables
    assert "grid_games" not in no_grid.tables
    assert "grid_game_id" not in no_grid.tables["core_games"].spec.column_names
    assert set(routed(full, name, source="grid", **alias)) == {"grid"}
    assert set(routed(full, name, source="leaguepedia", **alias)) == {"dataset"}
    with pytest.raises(MappingError, match="GRID alias in a no-GRID input"):
        routed(no_grid, name, source="grid", **alias)


def test_game_sides_are_not_match_or_draft_ordinals():
    layout = build_layout(with_grid=True)
    lp = routed(layout, "lp_games", game_id="demo", winner=2)
    match = routed(layout, "lp_matches", match_id="demo", winner=2)
    draft = routed(layout, "lp_draft_actions", game_id="demo", side=1, action="ban", slot=2, pb_team_number=2)
    oe = routed(layout, "oe_game_teams", game_id="demo-oe", side="Blue", team_id="demo-team", team_name="Demo",
                win=True)
    structure = routed(layout, "grid_structure_events", event_id="demo-event", game_id="demo-grid",
                      series_id="demo-series", structure_side="red")
    assert lp["dataset"]["winner"] == "red"
    assert match["dataset"]["winner"] == 2
    assert draft["dataset"]["side"] == "blue"
    assert draft["dataset"]["pb_team_number"] == 2
    assert oe["dataset"]["side"] == "blue"
    assert structure["grid"]["structure_side"] == "red"
    with pytest.raises(MappingError, match=r"lp_games\.winner: invalid side"):
        routed(layout, "lp_games", game_id="demo", winner=True)


@pytest.mark.parametrize(("name", "key", "pg_type"), [
    ("lp_games", "game_id", '"dataset"."game_id"'),
    ("gptilt_games", "game_id", '"dataset"."game_id"'),
    ("grid_games", "game_id", "text"),
    ("oe_games", "game_id", "text"),
    ("core_games", "grid_game_id", "text"),
    ("core_games", "blue_team_key", '"dataset"."team_key"'),
    ("core_champion_aliases", "champion_id", '"dataset"."champion_id"'),
    ("grid_draft_actions", "character_id", "text"),
    ("lp_games", "winner", '"dataset"."side"'),
    ("lp_matches", "winner", "bigint"),
    ("grid_structure_events", "structure_side", '"dataset"."side"'),
])
def test_canonical_types_do_not_leak_into_source_ids_or_ordinals(name, key, pg_type):
    route = build_layout(with_grid=True).tables[name]
    column = next(c for c in route.spec.columns if c.name == key)
    assert postgres_type(name, column) == pg_type


def test_only_explicit_canonical_patches_are_validated_and_raw_labels_survive():
    layout = build_layout(with_grid=True)
    row = {"game_id": "demo", "patch": "25.S1.3", "legacy_patch": "15.03", "patch_canonical": "15.3",
           "patch_major": 15, "patch_minor": 3}
    result = routed(layout, "lp_games", **row)["dataset"]
    assert {key: result[key] for key in row} == row
    with pytest.raises(MappingError, match="expected a canonical patch label"):
        routed(layout, "lp_games", **(row | {"patch_canonical": "15.03"}))
    with pytest.raises(MappingError, match="inconsistent with patch_canonical"):
        routed(layout, "lp_games", **(row | {"patch_minor": 4}))
    with pytest.raises(MappingError, match="invalid canonical patch"):
        routed(layout, "core_games", game_id="demo", patch="future")
    gptilt = routed(layout, "gptilt_games", game_id="demo", match_id="demo", tournament="demo",
                    team_blue="Demo Blue", team_red="Demo Red", patch="25.S1.3")
    assert gptilt["dataset"]["patch"] == "25.S1.3"
