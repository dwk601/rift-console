"""normalize -> validate on a tiny synthetic clone (own git repo, own meta tables)."""

import csv
import subprocess
from pathlib import Path

import pyarrow.parquet as pq
import pytest
import zstandard

from c9data.registry import Context
from c9data.sources.grid import normalize, tables, validate
from c9data.sources.grid.feed import FeedError

G1 = "game-1"
FEED = "lol/events_series-x_grid.jsonl.zst"


def git(cwd, *args):
    subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True)


def write_csv(path: Path, header: list[str], rows: list[list[str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(header)
        w.writerows(rows)


@pytest.fixture
def stl(tmp_path, world, series_row):
    d = tmp_path / "stl"
    world.games = [G1]
    world.draft(G1, "pick", "team-a", ("ch-1", "Alpha"))
    world.kill(G1, 10, "pa1", "pb1", assists=("pa2",))
    world.objective(G1, 100.5, "slayBaron", "pa1")
    world.objective(G1, 300.5, "destroyTurretPlateTop", "pb1")
    world.structure(G1, 500.5, "tower", "blue-turret-top-1", "pb1")
    world.finish()
    (d / "lol").mkdir(parents=True)
    with zstandard.open(d / FEED, "wt", encoding="utf-8") as fh:
        fh.write("\n".join(world.text()) + "\n")
    write_csv(d / "lol" / "series.csv", list(series_row), [[*series_row.values()][:-1] + [FEED]])
    write_csv(d / "meta" / "games.csv",
              ["title", "series_id", "game_id", "winner_team_id", "patch", "finished", "session_valid"],
              [["lol", "series-x", G1, "team-a", "9.1", "True", "True"]])
    write_csv(d / "meta" / "rosters.csv", ["title", "series_id", "game_id", "player_id", "character_id"],
              [["lol", "series-x", G1, p, c] for p, c in [("pa1", "ch-1"), ("pa2", "ch-2"), ("pb1", "ch-3"), ("pb2", "ch-4")]])
    git(d, "init", "-q")
    git(d, "config", "user.email", "t@example.invalid")
    git(d, "config", "user.name", "t")
    git(d, "add", "--", ".")
    git(d, "commit", "-q", "-m", "x")
    return d


def run(stl: Path, c9: Path, **kw):
    out = c9 / "processed" / "grid"
    ex = normalize.normalize(stl, out)
    normalize.write_source_json(out, {"grid_head": subprocess.run(["git", "rev-parse", "HEAD"], cwd=stl, capture_output=True, text=True).stdout.strip(),
                                      "normalize_seconds": kw.get("seconds", 1.0)})
    return ex, validate.validate(Context(c9, stl, "grid"))


def failed(rep):
    return [c.name for c in rep.checks if not c.ok]


def test_normalize_writes_every_table_with_spec_columns(stl, tmp_path):
    ex, _ = run(stl, tmp_path / "c9")
    for spec in tables.ALL:
        t = pq.read_table(tmp_path / "c9" / "processed" / "grid" / f"{spec.name}.parquet")
        assert t.column_names == spec.column_names
    assert {k: len(v) for k, v in ex.rows.items()} == {
        "series": 1, "games": 1, "teams": 2, "players": 4, "drafts": 1, "kills": 1, "objectives": 2, "structures": 1}


def test_validate_passes_on_synthetic_local_data(stl, tmp_path):
    _, rep = run(stl, tmp_path / "c9")
    assert failed(rep) == []
    assert rep.counts["grid_kill_events"] == 1


def test_validate_fails_on_meta_disagreement(stl, tmp_path):
    ex, _ = run(stl, tmp_path / "c9")
    write_csv(stl / "meta" / "games.csv", ["title", "series_id", "game_id", "winner_team_id", "patch", "finished", "session_valid"],
              [["lol", "series-x", G1, "team-b", "9.2", "True", "True"]])
    rep = validate.validate(Context(tmp_path / "c9", stl, "grid"))
    assert {"winner equals meta", "patch equals meta"} <= set(failed(rep))


def test_validate_fails_on_roster_difference(stl, tmp_path):
    run(stl, tmp_path / "c9")
    write_csv(stl / "meta" / "rosters.csv", ["title", "series_id", "game_id", "player_id", "character_id"],
              [["lol", "series-x", G1, "pa1", "ch-1"]])
    assert "(game, player, character) set equals meta/rosters.csv" in failed(validate.validate(Context(tmp_path / "c9", stl, "grid")))


def test_validate_fails_on_missing_feed(stl, tmp_path):
    run(stl, tmp_path / "c9")
    (stl / FEED).unlink()
    bad = failed(validate.validate(Context(tmp_path / "c9", stl, "grid")))
    assert "every LCK file listed in series.csv exists" in bad and "live re-stream" in bad


def test_validate_fails_on_jsonl_and_slow_normalize(stl, tmp_path):
    c9 = tmp_path / "c9"
    run(stl, c9, seconds=123.5)
    (c9 / "stray.jsonl").write_text("{}\n")
    rep = validate.validate(Context(c9, stl, "grid"))
    assert {"no *.jsonl under the data root or the GRID dir", "normalize under 90s"} <= set(failed(rep))


def test_validate_fails_when_processed_data_is_stale(stl, tmp_path):
    c9 = tmp_path / "c9"
    run(stl, c9)
    (stl / "extra.txt").write_text("x")
    git(stl, "add", "--", "extra.txt")
    git(stl, "commit", "-q", "-m", "y")
    assert "processed data built from the current clone HEAD" in failed(validate.validate(Context(c9, stl, "grid")))


def test_validate_missing_tables(stl, tmp_path):
    rep = validate.validate(Context(tmp_path / "empty", stl, "grid"))
    assert failed(rep) == ["tables present"]


def test_normalize_raises_when_final_count_has_no_event(stl, tmp_path, world):
    world.finish(mutate=lambda s: s["games"][0]["teams"][0]["objectives"].append(
        {"id": "slayRiftHerald", "type": "slayRiftHerald", "completionCount": 1}))
    with zstandard.open(stl / FEED, "wt", encoding="utf-8") as fh:
        fh.write("\n".join(world.text()) + "\n")
    with pytest.raises(FeedError, match="property violations"):
        normalize.normalize(stl, tmp_path / "out")
    assert not (tmp_path / "out").exists()


def test_normalize_raises_on_property_violation(stl, tmp_path, world):
    world.games = ["game-1"]
    world.kill("game-1", 1, "pa1", "pb1")
    world.finish(mutate=lambda s: s["games"][0]["teams"][0]["players"][0].update(kills=9))
    with zstandard.open(stl / FEED, "wt", encoding="utf-8") as fh:
        fh.write("\n".join(world.text()) + "\n")
    with pytest.raises(FeedError, match="property violations"):
        normalize.normalize(stl, tmp_path / "out")
    assert not (tmp_path / "out").exists()  # nothing written when the extraction is inconsistent
