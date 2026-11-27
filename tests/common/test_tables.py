import pyarrow.parquet as pq
import pytest

from c9data import privacy
from c9data.tables import Column, TableError, TableSpec, csv_cell, write_table

SPEC = TableSpec(
    "t_demo",
    (
        Column("game_id", "string", "id", nullable=False),
        Column("handle", "string", "person_handle"),
        Column("kills", "int", "number"),
    ),
    ("game_id",),
)


@pytest.mark.parametrize(
    "col",
    [
        "puuid", "riot_puuid", "externalLinks", "external_link", "real_name", "realname", "native_name",
        "birthdate", "date_of_birth", "nationality", "residency", "country", "social_media", "twitter",
        "mvp", "casters", "caster_pbp", "interview_with", "stats_page", "statspage", "link", "player_link",
        "Link", "playerLink",
    ],
)
def test_forbidden_columns_rejected(col, tmp_path):
    spec = TableSpec("t_bad", (Column("k", "string", "id", nullable=False), Column(col)), ("k",))
    with pytest.raises(TableError, match="privacy"):
        write_table(spec, [{"k": "a", col: "x"}], tmp_path)
    assert not list(tmp_path.glob("*"))


@pytest.mark.parametrize("col", ["linkage_score", "game_id", "handle", "kills", "blinking"])
def test_ordinary_columns_allowed(col):
    assert privacy.forbidden_column_reason(col) is None


def test_duplicate_pk_rejected(tmp_path):
    with pytest.raises(TableError, match="duplicate primary key"):
        write_table(SPEC, [{"game_id": "a"}, {"game_id": "a"}], tmp_path)
    assert not list(tmp_path.glob("*"))


def test_null_pk_and_unknown_column_rejected(tmp_path):
    with pytest.raises(TableError):
        write_table(SPEC, [{"game_id": None}], tmp_path)
    with pytest.raises(TableError, match="unknown columns"):
        write_table(SPEC, [{"game_id": "a", "extra": 1}], tmp_path)


def test_write_roundtrip_atomic(tmp_path):
    out = write_table(SPEC, [{"game_id": "a", "handle": "H", "kills": 3}, {"game_id": "b"}], tmp_path / "sub")
    assert out.name == "t_demo.parquet"
    t = pq.read_table(out)
    assert t.column_names == ["game_id", "handle", "kills"]
    assert t.to_pylist()[1] == {"game_id": "b", "handle": None, "kills": None}
    assert [p.name for p in out.parent.iterdir()] == ["t_demo.parquet"]


def test_bad_type_rejected(tmp_path):
    with pytest.raises(TableError):
        write_table(SPEC, [{"game_id": "a", "kills": "many"}], tmp_path)


def test_spec_validation():
    with pytest.raises(TableError):
        TableSpec("x", (Column("a"),), ("b",))
    with pytest.raises(TableError):
        Column("a", kind="nonsense")


def test_paren_names_and_csv_cell():
    assert privacy.parenthesised_names(["Handle (Real Name)", "Handle", None, "A B (C)"]) == [
        "Handle (Real Name)",
        "A B (C)",
    ]
    assert csv_cell(None) == "" and csv_cell(3) == "3" and csv_cell("x") == "x"
