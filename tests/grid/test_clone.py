import subprocess
from pathlib import Path

import pytest

from c9data.sources.grid import clone

SERIES_CSV = (
    "series_id,event,stage,scheduled_start,teams,file\n"
    "s-1,LCK - Test Cup 2000,Groups,2000-01-01T00:00:00Z,A vs B,lol/events_s-1_grid.jsonl.zst\n"
    "s-2,LCK Academy - Test,Groups,2000-01-01T00:00:00Z,A vs B,lol/events_s-2_grid.jsonl.zst\n"
    "s-3,LEC - Test,Groups,2000-01-01T00:00:00Z,A vs B,lol/events_s-3_grid.jsonl.zst\n"
    "s-4,LCK - Test Split 2000,Playoffs,2000-01-01T00:00:00Z,A vs B,lol/events_s-4_grid.jsonl.zst\n"
)


def g(cwd: Path, *args: str) -> str:
    r = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True)
    return r.stdout


@pytest.fixture
def upstream(tmp_path: Path) -> Path:
    up = tmp_path / "upstream"
    (up / "lol").mkdir(parents=True)
    (up / "meta").mkdir()
    (up / "val").mkdir()
    g(up, "init", "-q")
    g(up, "config", "user.email", "t@example.invalid")
    g(up, "config", "user.name", "t")
    g(up, "config", "uploadpack.allowFilter", "true")
    (up / "lol" / "series.csv").write_text(SERIES_CSV)
    (up / "README.md").write_text("x\n")
    (up / "meta" / "games.csv").write_text("a,b\n")
    for i in (1, 2, 3, 4):
        (up / "lol" / f"events_s-{i}_grid.jsonl.zst").write_bytes(b"x")
    (up / "val" / "v.zst").write_bytes(b"x")
    g(up, "add", "--", ".")
    g(up, "commit", "-q", "-m", "init")
    return up


def test_lck_series_filter(tmp_path):
    (tmp_path / "lol").mkdir()
    (tmp_path / "lol" / "series.csv").write_text(SERIES_CSV)
    assert [r["series_id"] for r in clone.lck_series(tmp_path)] == ["s-1", "s-4"]


def test_offline_without_clone_fails(tmp_path):
    with pytest.raises(clone.CloneError, match="offline"):
        clone.ensure_clone(tmp_path / "nope", offline=True)


def test_refuses_non_empty_non_clone_dir(tmp_path):
    d = tmp_path / "d"
    d.mkdir()
    (d / "f").write_text("x")
    with pytest.raises(clone.CloneError, match="not a git clone"):
        clone.ensure_clone(d, url="unused")


def test_sparse_clone_checks_out_only_lck_files_and_never_narrows(tmp_path, upstream):
    dest = tmp_path / "clone"
    sha = clone.ensure_clone(dest, url=upstream.as_uri(), log=lambda s: None)
    assert sha == g(upstream, "rev-parse", "HEAD").strip()
    files = {p.name for p in dest.rglob("*") if p.is_file() and ".git" not in p.parts}
    assert files == {"README.md", "series.csv", "games.csv", "events_s-1_grid.jsonl.zst", "events_s-4_grid.jsonl.zst"}
    # a wider existing clone is never narrowed
    g(dest, "sparse-checkout", "set", "--no-cone", "/*.md", "/lol/series.csv", "/meta/*.csv", "/val/*", "/lol/events_s-3_grid.jsonl.zst")
    clone.ensure_clone(dest, url=upstream.as_uri(), log=lambda s: None)
    files = {p.name for p in dest.rglob("*") if p.is_file() and ".git" not in p.parts}
    assert {"v.zst", "events_s-3_grid.jsonl.zst", "events_s-1_grid.jsonl.zst"} <= files
    # offline works on the finished clone
    assert clone.ensure_clone(dest, offline=True) == sha


def test_offline_reports_missing_feeds(tmp_path, upstream):
    dest = tmp_path / "clone"
    clone.ensure_clone(dest, url=upstream.as_uri(), log=lambda s: None)
    (dest / "lol" / "events_s-4_grid.jsonl.zst").unlink()
    with pytest.raises(clone.CloneError, match="1 LCK feed files missing"):
        clone.ensure_clone(dest, offline=True)
