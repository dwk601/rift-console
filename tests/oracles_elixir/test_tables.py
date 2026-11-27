from c9data import privacy
from c9data.sources.oracles_elixir.tables import PLAYERS, TEAMS, specs
from c9data.tables import write_table


def test_specs_pass_privacy_and_write_empty(tmp_path):
    for s in specs():
        assert privacy.check_columns(s.column_names) == []
        assert write_table(s, [], tmp_path).is_file()


def test_no_url_or_name_columns_and_handle_kind():
    for s in specs():
        assert "url" not in s.column_names
    assert PLAYERS.columns_of_kind("person_handle") == ["player_handle"]
    assert TEAMS.columns_of_kind("person_handle") == []
