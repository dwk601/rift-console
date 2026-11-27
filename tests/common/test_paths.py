import pytest

from c9data import paths


def env_for(tmp_path, c9="c9", stl="stl"):
    return {"C9_DATA_DIR": str(tmp_path / c9), "STL_DATA_DIR": str(tmp_path / stl)}


def test_ok(tmp_path, repo):
    p = paths.resolve_paths(env_for(tmp_path), repo)
    assert p.c9_data_dir == (tmp_path / "c9").resolve()
    assert p.processed("grid") == p.c9_data_dir / "processed" / "grid"
    assert p.manifest.name == "manifest.json"


def test_grid_inside_repo_raises(tmp_path, repo):
    env = {"C9_DATA_DIR": str(tmp_path / "c9"), "STL_DATA_DIR": str(repo / "stl")}
    with pytest.raises(paths.PathsError, match="worktree"):
        paths.resolve_paths(env, repo)


def test_grid_inside_c9_git_tree_raises(tmp_path, repo):
    (repo / ".gitignore").write_text("data/raw/\ndata/cache/\ndata/processed/\ndata/exports/\n*.duckdb\n")
    other = tmp_path / "other"
    other.mkdir()
    env = {"C9_DATA_DIR": str(repo / "data"), "STL_DATA_DIR": str(other / "stl")}
    # grid outside both: fine
    paths.resolve_paths(env, repo)
    # c9 tree is a second repo that holds the grid dir
    tree = tmp_path / "tree"
    tree.mkdir()
    import subprocess

    subprocess.run(["git", "init", "-q"], cwd=tree, check=True)
    (tree / ".gitignore").write_text("data/raw/\ndata/cache/\ndata/processed/\ndata/exports/\n*.duckdb\n")
    env = {"C9_DATA_DIR": str(tree / "data"), "STL_DATA_DIR": str(tree / "grid")}
    with pytest.raises(paths.PathsError, match="git tree"):
        paths.resolve_paths(env, repo)


def test_c9_in_unignored_git_tree_raises(tmp_path, repo):
    env = {"C9_DATA_DIR": str(repo / "data"), "STL_DATA_DIR": str(tmp_path / "stl")}
    with pytest.raises(paths.PathsError, match="does not ignore"):
        paths.resolve_paths(env, repo)


def test_defaults(repo):
    (repo / ".gitignore").write_text("data/raw/\ndata/cache/\ndata/processed/\ndata/exports/\n*.duckdb\n")
    p = paths.resolve_paths({}, repo)
    assert p.c9_data_dir == (repo / "data").resolve()
    assert p.stl_data_dir == (repo.parent / paths.GRID_DIR_NAME).resolve()


def test_setting_reads_dotenv_env_wins(repo):
    (repo / ".env").write_text("C9_HTTP_CONTACT=file@example.invalid\n")
    assert paths.setting("C9_HTTP_CONTACT", {}, repo) == "file@example.invalid"
    assert paths.setting("C9_HTTP_CONTACT", {"C9_HTTP_CONTACT": "env@example.invalid"}, repo) == "env@example.invalid"


def test_duckdb_temp_and_wal_files_are_gitignored():
    import subprocess
    from pathlib import Path

    repo = Path(__file__).resolve().parents[2]
    names = ["data/.c9.duckdb.abc.tmp", "data/c9.duckdb.wal", "data/.z.tmp", "data/c9.duckdb.tmp"]
    r = subprocess.run(["git", "check-ignore", *names], cwd=repo, capture_output=True, text=True)
    assert r.stdout.split() == names
