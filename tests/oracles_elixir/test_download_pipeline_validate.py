import csv
import datetime as dt
import hashlib
import json
import sys
from pathlib import Path

import httpx
import pyarrow.parquet as pq
import pytest

sys.path.insert(0, str(Path(__file__).parent))

from oe_helpers import LCK_TEAMS, game_rows

from c9data.paths import Paths
from c9data.registry import Context
from c9data.sources.oracles_elixir import download, pipeline
from c9data.sources.oracles_elixir.validate import validate
from c9data.tables import write_table

HEADER = list(game_rows("x")[0])


def csv_bytes(rows):
    import io

    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=HEADER, extrasaction="ignore")
    w.writeheader()
    w.writerows(rows)
    return buf.getvalue().encode()


def files_payload():
    first, second = [], []
    for i in range(5):
        (first if i < 3 else second).extend(game_rows(f"g{i}", blue=LCK_TEAMS[2 * i], red=LCK_TEAMS[2 * i + 1]))
    return {download.FILE_IDS[2025]: csv_bytes(first), download.FILE_IDS[2026]: csv_bytes(second)}


class Server:
    def __init__(self, payload, content_type="application/octet-stream"):
        self.payload, self.calls, self.content_type = payload, [], content_type

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request.url.params["id"])
        return httpx.Response(
            200,
            content=self.payload[request.url.params["id"]],
            headers={"content-type": self.content_type, "last-modified": "Wed, 01 Jan 2025 00:00:00 GMT"},
        )


def fixed_paths(tmp_path):
    return Paths(tmp_path / "repo", tmp_path / "data", tmp_path / "grid")


def test_download_records_sha_and_reuses_raw(tmp_path):
    payload = files_payload()
    srv = Server(payload)
    raw = tmp_path / "raw"
    sleeps = []
    files = download.ensure_raw(raw, transport=httpx.MockTransport(srv), sleep=sleeps.append)
    assert len(srv.calls) == 2 and sleeps == [3.0]
    f = files[0]
    assert f.sha256 == hashlib.sha256(payload[download.FILE_IDS[2025]]).hexdigest()
    assert f.last_modified == "Wed, 01 Jan 2025 00:00:00 GMT" and f.size == len(payload[download.FILE_IDS[2025]])
    assert (raw / download.file_name(2026)).is_file()
    assert json.loads((raw / "_raw.json").read_text())["2025"]["sha256"] == f.sha256
    assert not [p for p in raw.iterdir() if p.name.endswith(".tmp")]
    # second run: zero transport calls
    srv.calls.clear()
    again = download.ensure_raw(raw, transport=httpx.MockTransport(srv))
    assert srv.calls == [] and [x.sha256 for x in again] == [x.sha256 for x in files]
    # --refresh downloads both again
    download.ensure_raw(raw, refresh=True, transport=httpx.MockTransport(srv), sleep=lambda s: None)
    assert len(srv.calls) == 2


def test_offline_without_raw_fails_and_html_rejected(tmp_path):
    with pytest.raises(download.DownloadError, match="offline"):
        download.ensure_raw(tmp_path / "raw", offline=True)
    srv = Server(files_payload(), content_type="text/html; charset=utf-8")
    with pytest.raises(download.DownloadError, match="HTML"):
        download.ensure_raw(tmp_path / "raw2", transport=httpx.MockTransport(srv))
    assert not [p for p in (tmp_path / "raw2").iterdir() if p.suffix == ".csv"]


def test_verify_detects_changed_raw(tmp_path):
    files = download.ensure_raw(tmp_path / "raw", transport=httpx.MockTransport(Server(files_payload())), sleep=lambda s: None)
    assert download.verify_raw(files) == []
    files[0].path.write_bytes(files[0].path.read_bytes() + b"x")
    assert download.verify_raw(files)


def test_pipeline_end_to_end_then_validate(tmp_path):
    paths = fixed_paths(tmp_path)
    srv = Server(files_payload())
    res = pipeline.run(paths, transport=httpx.MockTransport(srv), min_interval=0)
    assert res.counts == {"oe_games": 5, "oe_game_teams": 10, "oe_game_players": 50}
    assert res.requests == 2
    out = paths.processed("oracles_elixir")
    assert sorted(p.name for p in out.iterdir()) == [
        "_source.json", "oe_game_players.parquet", "oe_game_teams.parquet", "oe_games.parquet"]
    assert pq.read_table(out / "oe_games.parquet").num_rows == 5
    # offline rerun: no transport at all
    res2 = pipeline.run(paths, offline=True)
    assert res2.requests == 0 and res2.counts == res.counts

    rep = validate(Context(paths.c9_data_dir, paths.stl_data_dir, "oracles_elixir"))
    assert rep.ok, [c for c in rep.checks if not c.ok]
    assert rep.counts["oe_games"] == 5


def _tamper(paths, table, edit):
    f = paths.processed("oracles_elixir") / f"{table}.parquet"
    t = pq.read_table(f)
    rows = t.to_pylist()
    edit(rows)
    from c9data.sources.oracles_elixir.tables import specs

    spec = next(s for s in specs() if s.name == table)
    write_table(spec, rows, f.parent)


@pytest.fixture
def built(tmp_path):
    paths = fixed_paths(tmp_path)
    pipeline.run(paths, transport=httpx.MockTransport(Server(files_payload())), min_interval=0)
    return paths


def _failed(paths):
    rep = validate(Context(paths.c9_data_dir, paths.stl_data_dir, "oracles_elixir"))
    return [c.name for c in rep.checks if not c.ok]


def test_validate_fails_on_missing_player_row(built):
    _tamper(built, "oe_game_players", lambda rows: rows.pop())
    assert "12 rows per game (2 team + 10 player)" in _failed(built)


def test_validate_fails_on_winner_mismatch(built):
    def edit(rows):
        rows[0]["winner_team_id"] = rows[0]["red_team_id"]

    _tamper(built, "oe_games", edit)
    assert "game winner and sides agree with team rows" in _failed(built)


def test_validate_fails_on_parenthesised_handle(built):
    def edit(rows):
        rows[0]["player_handle"] = "Handle (Real Name)"

    _tamper(built, "oe_game_players", edit)
    assert "no person_handle shaped like 'Handle (Real Name)'" in _failed(built)


def test_validate_fails_when_a_table_is_missing(built):
    (built.processed("oracles_elixir") / "oe_games.parquet").unlink()
    assert _failed(built) == ["tables exist"]


def test_validate_rejects_stale_lck_team_count_in_source_record(built):
    src = built.processed("oracles_elixir") / "_source.json"
    doc = json.loads(src.read_text())
    doc["stats"]["lck_team_ids"] += 1
    src.write_text(json.dumps(doc))
    assert _failed(built) == ["source record LCK team count matches scoped games"]
