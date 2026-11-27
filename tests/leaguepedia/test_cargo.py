import re

import pytest

from c9data.http import ApiError, ThrottledClient
from c9data.sources.leaguepedia import cargo
from c9data.sources.leaguepedia import fields as F

URL = "https://example.invalid/api.php"


def client(clock, transport, tmp_path=None, **kw):
    return ThrottledClient(
        min_interval=3.0, cache_dir=tmp_path, transport=transport, clock=clock, sleep=clock.sleep, **kw
    )


def test_paging_offsets_and_stable_order(clock, make_transport):
    data = {"games": [{"game_id": f"G{i:04d}"} for i in range(1000)]}
    t = make_transport(data)
    rows = cargo.Cargo(client(clock, t), URL).all_rows("games")
    assert len(rows) == 1000
    assert [c["offset"] for c in t.calls] == ["0", "500", "1000"]
    assert {c["order_by"] for c in t.calls} == {"SG.GameId"}
    assert {c["limit"] for c in t.calls} == {"500"}


def test_paging_stops_on_short_page(clock, make_transport):
    t = make_transport({"games": [{"game_id": f"G{i}"} for i in range(1100)]})
    assert len(cargo.Cargo(client(clock, t), URL).all_rows("games")) == 1100
    assert [c["offset"] for c in t.calls] == ["0", "500", "1000"]


def test_precision_keys_dropped_and_html_unescaped(clock, make_transport):
    t = make_transport({"tournaments": [{"name": "A &amp; B ", "year": "2025"}]})
    (row,) = cargo.Cargo(client(clock, t), URL).all_rows("tournaments")
    assert row["name"] == "A & B" and "year__precision" not in row


def test_requested_fields_subset_of_allow_list_and_aliased():
    for table in F.TABLES:
        p = cargo.build_params(table)
        _, a, _ = F.TABLES[table]
        requested = [f.split("=") for f in p["fields"].split(",")]
        assert [r[0] for r in requested] == [f"{a}.{f}" for f in F.ALLOW[table]]
        assert all(r[1] == F.alias(r[0].split(".", 1)[1]) for r in requested)
        assert set(r[0].split(".", 1)[1] for r in requested) <= set(F.ALLOW[table])


def test_forbidden_names_never_in_any_query_string():
    pat = re.compile(r"\b(" + "|".join(F.FORBIDDEN_FIELDS + F.FORBIDDEN_TABLES) + r")\b", re.IGNORECASE)
    for table in F.TABLES:
        for p in (cargo.build_params(table), cargo.build_params(table, offset=500), cargo.build_params(table, count=True)):
            text = " ".join(f"{k}={v}" for k, v in p.items())
            assert not pat.search(text), (table, pat.search(text))
    assert not {f for fs in F.ALLOW.values() for f in fs} & set(F.FORBIDDEN_FIELDS)


def test_allow_list_sizes_as_counted_from_plan():
    assert {k: len(v) for k, v in F.ALLOW.items()} == {
        "tournaments": 12, "matches": 20, "games": 43, "players": 30, "picks_bans": 45,
    }


def test_scope_where_and_count_query():
    p = cargo.build_params("players", count=True)
    assert p["fields"] == "COUNT(*)=n" and "order_by" not in p and "offset" not in p
    assert p["join_on"] == "SP.OverviewPage=T.OverviewPage"
    assert "T.Year IN (2025,2026)" in p["where"] and '"LoL Champions Korea"' in p["where"]
    assert "join_on" not in cargo.build_params("tournaments")


def test_cache_second_identical_query_makes_no_call(clock, make_transport, tmp_path):
    t = make_transport({"games": [{"game_id": "G1"}]})
    c = client(clock, t, tmp_path)
    cg = cargo.Cargo(c, URL)
    first = cg.all_rows("games")
    n = len(t.calls)
    assert cargo.Cargo(c, URL).all_rows("games") == first and len(t.calls) == n


def test_backoff_through_cargo_path(clock, make_transport):
    rl = {"error": {"code": "ratelimited", "info": "slow down"}}
    t = make_transport({}, script=[rl, rl, {"cargoquery": [{"title": {"game_id": "G1"}}]}])
    rows = cargo.Cargo(client(clock, t), URL).all_rows("games")
    assert rows == [{"game_id": "G1"}] and len(t.calls) == 3
    assert [s for s in clock.sleeps if s >= 30] == [30.0, 60.0]


def test_api_error_is_fatal_and_not_cached(clock, make_transport, tmp_path):
    bad = {"error": {"code": "MWException", "info": "unknown field"}}
    t = make_transport({"games": []}, script=[bad])
    cg = cargo.Cargo(client(clock, t, tmp_path), URL)
    with pytest.raises(ApiError):
        cg.page("games", 0)
    assert len(t.calls) == 1 and not [f for f in tmp_path.rglob("*.bin")]
    assert cg.page("games", 0) == [] and len(t.calls) == 2


def test_lock_is_exclusive(tmp_path):
    with cargo.Lock(tmp_path):
        with pytest.raises(cargo.LockHeld):
            with cargo.Lock(tmp_path):
                pass
    with cargo.Lock(tmp_path):
        pass


def test_wait_for_previous_process(tmp_path):
    waits = []
    assert cargo.wait_for_previous_process(tmp_path, 3.0, waits.append) == 0.0
    (tmp_path / cargo.LAST_NAME).touch()
    cargo.wait_for_previous_process(tmp_path, 3.0, waits.append)
    assert len(waits) == 1 and 0 < waits[0] <= 3.0


def test_html_and_shapeless_bodies_are_not_cached(clock, tmp_path):
    import httpx

    from c9data.http import CacheMiss

    class Raw(httpx.BaseTransport):
        def __init__(self, content, ctype):
            self.content, self.ctype = content, ctype

        def handle_request(self, request):
            return httpx.Response(200, content=self.content, headers={"content-type": self.ctype}, request=request)

    for content, ctype in ((b"<html>down</html>", "text/html"), (b'{"warnings": {}}', "application/json")):
        with pytest.raises(ApiError):
            cargo.Cargo(client(clock, Raw(content, ctype), tmp_path), URL).page("games", 0)
        assert not list(tmp_path.rglob("*.bin"))
        with pytest.raises(CacheMiss):
            cargo.Cargo(client(clock, Raw(content, ctype), tmp_path, offline=True), URL).page("games", 0)
