import pytest

from c9data.names import ChampionResolver, UnknownChampion, norm_key, strip_name

ROWS = [
    {"id": 266, "name": "Aatrox", "alias": "Aatrox"},
    {"id": 62, "name": "Wukong", "alias": "MonkeyKing"},
    {"id": 3 * 10_000 + 1, "name": "Aatrox", "alias": "Mode"},
]


def test_strip_and_key():
    assert strip_name(" Team A ") == "Team A"
    assert strip_name("None") is None and strip_name("") is None and strip_name(None) is None
    assert norm_key("T1 (Test)") == norm_key("t1test")


def test_resolver():
    r = ChampionResolver(ROWS)
    assert r.resolve("Aatrox") == 266
    assert r.resolve("aatrox") == 266
    assert r.resolve("monkeyking") == 62
    assert r.resolve(None) is None and r.resolve("") is None
    with pytest.raises(UnknownChampion):
        r.resolve("Nobody")


def test_mode_variant_listed_before_the_standard_row_is_ignored():
    r = ChampionResolver(
        [
            {"id": 3 * 10_000 + 1, "name": "Aatrox", "alias": "Mode"},
            {"id": 266, "name": "Aatrox", "alias": "Aatrox"},
            {"id": 3 * 10_000 + 2, "name": "Wukong", "alias": "Mode2"},
        ]
    )
    assert r.resolve("Aatrox") == 266 and r.resolve("aatrox") == 266
    with pytest.raises(UnknownChampion):
        r.resolve("Wukong")  # only a mode variant exists


def test_exact_name_beats_casefold_match():
    r = ChampionResolver([{"id": 20, "name": "nunu", "alias": "a"}, {"id": 10, "name": "Nunu", "alias": "b"}])
    assert r.resolve("Nunu") == 10
    assert r.resolve("nunu") == 20
    assert r.resolve("NUNU") == 20


def test_champions_never_returns_non_standard_rows():
    from c9data.core.build import Champions

    def row(cid, name, std, patch=(15, 1)):
        return {"id": cid, "name": name, "alias": name, "is_standard": std, "patch_major": patch[0], "patch_minor": patch[1]}

    ch = Champions([row(30_001, "Ahri", True), row(77, "Ahri", False), row(-1, "None", False), row(103, "Ahri", True)])
    assert ch.id_of("lp", "Ahri") == 103
    ch2 = Champions([row(77, "Zed", False)])
    from c9data.core.build import CoreBuildError

    with pytest.raises(CoreBuildError):
        ch2.id_of("lp", "Zed")
