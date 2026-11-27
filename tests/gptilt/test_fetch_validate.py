import json

import httpx
import pyarrow.parquet as pq
import pytest
from gptilt_synthetic import REV, game, raw_bytes, world

from c9data.validation import SourceReport
from c9data.paths import Paths
from c9data.registry import Context
from c9data.sources.gptilt import fetch, tables, validate


class Transport(httpx.BaseTransport):
    def __init__(self, bodies):
        self.bodies = bodies
        self.calls: list[httpx.Request] = []

    def handle_request(self, request):
        self.calls.append(request)
        kind = request.url.path.rsplit("/", 1)[1].removesuffix(".parquet")
        return httpx.Response(200, content=self.bodies[kind], request=request)


@pytest.fixture
def paths(tmp_path):
    return Paths(tmp_path / "repo", tmp_path / "c9", tmp_path / "stl")


def run(paths, bodies=None, **kw):
    t = Transport(bodies or raw_bytes(*world()))
    res = fetch.run(paths, revision=kw.pop("revision", REV), transport=t, min_interval=0.0, out=lambda s: None, **kw)
    return res, t


def test_download_uses_pinned_resolve_urls_and_user_agent(paths):
    res, t = run(paths)
    assert res["requests"] == 3
    assert {c.url.path for c in t.calls} == {
        f"/datasets/{tables.HF_REPO}/resolve/{REV}/{p}" for p in tables.RAW_FILES.values()
    }
    assert all(c.headers["user-agent"].startswith("c9-stl-hackathon-dataset/0.1") for c in t.calls)
    assert (paths.raw("gptilt") / "games.parquet").is_file()
    src = json.loads((paths.processed("gptilt") / "_source.json").read_text())
    assert src["revision"] == REV and src["stats"]["scope_games"] == 2
    assert src["files"]["games"]["rows"] == 5


def test_second_run_reuses_raw_and_offline_makes_no_requests(paths):
    run(paths)
    res, t = run(paths)
    assert res["requests"] == 0 and t.calls == []
    res, t = run(paths, offline=True)
    assert res["requests"] == 0 and t.calls == []


def test_offline_without_raw_fails(paths):
    with pytest.raises(fetch.FetchError):
        run(paths, offline=True)


def test_new_revision_or_tampered_raw_redownloads(paths):
    run(paths)
    res, _ = run(paths, revision="b" * 40)
    assert res["requests"] == 3
    (paths.raw("gptilt") / "games.parquet").write_bytes(b"tampered")
    res, _ = run(paths, revision="b" * 40)
    assert res["requests"] == 3
    assert pq.read_table(paths.raw("gptilt") / "games.parquet").num_rows == 5


def test_bad_revision_rejected(paths):
    with pytest.raises(fetch.FetchError):
        run(paths, revision="main")


def report(paths):
    return validate.validate(Context(paths.c9_data_dir, paths.stl_data_dir, "gptilt"))


def failures(rep: SourceReport):
    return [c.name for c in rep.checks if not c.ok]


@pytest.mark.parametrize("revision", [REV, tables.DEFAULT_REVISION])
def test_validate_accepts_consistent_tables_at_any_revision(paths, revision):
    run(paths, revision=revision)
    rep = report(paths)
    assert failures(rep) == []
    assert rep.counts["gptilt_games"] == 2
    src = paths.processed("gptilt") / "_source.json"
    doc = json.loads(src.read_text())
    doc["stats"]["scope_games"] += 1
    src.write_text(json.dumps(doc))
    assert "stats agree with tables" in failures(report(paths))


def test_validate_catches_orphan_game_and_missing_tournament(paths):
    T, M, G = world()
    G.append(game("G7", "M_missing", "T_lck", "Alpha", "Beta", n="2"))
    run(paths, bodies=raw_bytes(T, M, G))
    assert "every scoped game's match exists" in failures(report(paths))


def test_validate_catches_unpinned_source_file(paths):
    run(paths)
    (paths.processed("gptilt") / "_source.json").unlink()
    assert "source file" in failures(report(paths))


def test_validate_missing_tables_do_not_crash(paths):
    paths.processed("gptilt").mkdir(parents=True)
    assert any("exists" in n for n in failures(report(paths)))
