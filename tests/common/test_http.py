import json

import httpx
import pytest

from c9data.http import ApiError, CacheMiss, ThrottledClient, cache_key, user_agent


class Transport(httpx.BaseTransport):
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls: list[httpx.Request] = []

    def handle_request(self, request):
        self.calls.append(request)
        body = self.responses.pop(0) if len(self.responses) > 1 else self.responses[0]
        return httpx.Response(200, json=body, request=request)


def make(clock, transport, tmp_path=None, **kw):
    return ThrottledClient(
        min_interval=3.0, cache_dir=tmp_path, transport=transport, clock=clock, sleep=clock.sleep, **kw
    )


def test_user_agent():
    assert user_agent().startswith("c9-stl-hackathon-dataset/0.1 (local research pipeline)")
    assert user_agent("me@example.invalid").endswith(" me@example.invalid")


def test_throttle_min_interval(clock):
    starts = []
    t = Transport([{"ok": 1}])
    orig = t.handle_request

    def spy(req):
        starts.append(clock())
        return orig(req)

    t.handle_request = spy
    c = make(clock, t)
    for i in range(5):
        if i == 2:
            clock.advance(10)
        c.get_json("https://x.invalid/api", {"n": i})
    gaps = [b - a for a, b in zip(starts, starts[1:])]
    assert len(starts) == 5 and all(g >= 3.0 - 1e-9 for g in gaps)


def test_backoff_ratelimited_twice_then_ok(clock):
    rl = {"error": {"code": "ratelimited"}}
    t = Transport([rl, rl, {"ok": 1}])
    c = make(clock, t, backoff_base=30.0)
    assert c.get_json("https://x.invalid/api", {"a": 1}) == {"ok": 1}
    assert len(t.calls) == 3 and c.requests == 3
    backoffs = [s for s in clock.sleeps if s >= 30]
    assert backoffs == [30.0, 60.0]


def test_backoff_gives_up(clock):
    t = Transport([{"error": {"code": "ratelimited"}}])
    c = make(clock, t, max_tries=3)
    with pytest.raises(ApiError):
        c.get_json("https://x.invalid/api")
    assert len(t.calls) == 3


def test_errors_never_cached(clock, tmp_path):
    t = Transport([{"error": {"code": "badfield"}}, {"ok": 2}])
    c = make(clock, t, tmp_path)
    with pytest.raises(ApiError):
        c.get_json("https://x.invalid/api", {"a": 1})
    assert not list(tmp_path.rglob("*.bin"))
    assert c.get_json("https://x.invalid/api", {"a": 1}) == {"ok": 2}
    assert len(t.calls) == 2


def test_cache_hit_and_param_order(clock, tmp_path):
    t = Transport([{"ok": 3}])
    c = make(clock, t, tmp_path)
    a = c.get_json("https://x.invalid/api", {"a": 1, "b": 2})
    b = c.get_json("https://x.invalid/api", {"b": 2, "a": 1})
    assert a == b == {"ok": 3}
    assert len(t.calls) == 1 and c.cache_hits == 1
    assert cache_key("u", {"a": 1, "b": 2}) == cache_key("u", {"b": 2, "a": 1})
    assert cache_key("u", {"a": 1}) != cache_key("u", {"a": 2})
    fresh = make(clock, Transport([{"x": 0}]), tmp_path)
    assert fresh.get_json("https://x.invalid/api", {"a": 1, "b": 2}) == {"ok": 3}
    assert not [p for p in tmp_path.rglob("*") if p.name.endswith(".tmp")]


def test_offline(clock, tmp_path):
    t = Transport([{"ok": 4}])
    make(clock, t, tmp_path).get_json("https://x.invalid/api")
    off = make(clock, Transport([{"x": 0}]), tmp_path, offline=True)
    assert off.get_json("https://x.invalid/api") == {"ok": 4}
    assert off.requests == 0
    with pytest.raises(CacheMiss):
        off.get_json("https://x.invalid/other")


def test_sends_user_agent(clock):
    t = Transport([{"ok": 1}])
    c = ThrottledClient(user_agent="ua-test", transport=t, clock=clock, sleep=clock.sleep)
    c.get_json("https://x.invalid/api")
    assert t.calls[0].headers["user-agent"] == "ua-test"
    assert json.loads(c.get_bytes("https://x.invalid/api", use_cache=False)) == {"ok": 1}


class RawTransport(httpx.BaseTransport):
    def __init__(self, body, ctype):
        self.body, self.ctype, self.calls = body, ctype, 0

    def handle_request(self, request):
        self.calls += 1
        return httpx.Response(200, content=self.body, headers={"content-type": self.ctype}, request=request)


def test_non_json_body_is_not_cached_and_offline_is_cache_miss(clock, tmp_path):
    c = make(clock, RawTransport(b"<html>maintenance</html>", "text/html"), tmp_path)
    with pytest.raises(ApiError):
        c.get_json("https://x.invalid/api", {"a": 1})
    assert not list(tmp_path.rglob("*.bin"))
    off = make(clock, RawTransport(b"x", "text/html"), tmp_path, offline=True)
    with pytest.raises(CacheMiss):
        off.get_json("https://x.invalid/api", {"a": 1})


def test_rejected_by_check_is_not_cached_and_bad_cache_entry_is_discarded(clock, tmp_path):
    def check(body):
        if "rows" not in body:
            raise ApiError("no rows")

    c = make(clock, Transport([{"junk": 1}]), tmp_path)
    with pytest.raises(ApiError):
        c.get_json("https://x.invalid/api", check=check)
    assert not list(tmp_path.rglob("*.bin"))
    make(clock, Transport([{"junk": 1}]), tmp_path).get_json("https://x.invalid/api")  # unchecked caller caches it
    assert len(list(tmp_path.rglob("*.bin"))) == 1
    good = make(clock, Transport([{"rows": []}]), tmp_path)
    assert good.get_json("https://x.invalid/api", check=check) == {"rows": []}
    assert good.requests == 1
