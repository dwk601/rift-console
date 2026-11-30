import datetime as dt
import json
from importlib import import_module
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, call

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from c9data import registry as registry_module
from c9data.registry import Context, Registry, default_registry
from c9data.validation import SourceReport
from scripts import validate

NOW = dt.datetime(2026, 1, 2, 3, 4, 5, tzinfo=dt.UTC)


def passing(ctx):
    r = SourceReport(ctx.source, counts={"rows": 3}, revisions={"rev": "r1"})
    r.invariant("ok", True)
    return r


def stub(ctx):
    raise NotImplementedError("stub")


class Env:
    def __init__(self, tmp_path, repo, stl):
        self.c9 = tmp_path / "c9data"
        self.repo = repo
        self.env = {"C9_DATA_DIR": str(self.c9), "STL_DATA_DIR": str(stl)}

    def run(self, argv, registry):
        lines: list[str] = []
        rc = validate.main(
            argv, registry=registry, repo_root=self.repo, env=self.env, out=lines.append, now=lambda: NOW,
        )
        return rc, "\n".join(lines)


@pytest.fixture
def env(tmp_path, repo, stl_dir, stage_files):
    stage_files(repo, {"a.md": "x\n"})
    return Env(tmp_path, repo, stl_dir)


def reg(**validators):
    return Registry(validators)


def test_source_stub_fails(env):
    rc, out = env.run(["--source", "a"], reg(a=stub))
    assert rc == 1 and out.splitlines()[-2:] == ["FAIL a: not implemented (stub)", "RESULT FAIL"]


def test_source_passing(env):
    rc, out = env.run(["--source", "a"], reg(a=passing, b=stub))
    assert rc == 0 and "PASS a" in out and "PASS git guard" in out


def test_git_only(env):
    rc, out = env.run(["--git-only"], reg(a=stub))
    assert rc == 0 and "RESULT OK" in out


def test_git_guard_failure_exits_nonzero(env, stage_files):
    stage_files(env.repo, {"x.zst": b"\0"})
    rc, out = env.run(["--git-only"], reg(a=passing))
    assert rc == 1 and "forbidden file type" in out


def test_all_with_one_stub_fails(env):
    rc, out = env.run(["--all"], reg(b=stub, a=passing))
    assert rc == 1
    assert out.splitlines()[-3:] == ["FAIL b: not implemented (stub)", "PASS a: 1 checks", "RESULT FAIL"]
    rc, out = env.run(["--all"], reg(a=passing, b=passing))
    assert rc == 0 and out.splitlines()[-3:] == ["PASS a: 1 checks", "PASS b: 1 checks", "RESULT OK"]


def test_manifest_written_only_with_all_and_success(env):
    manifest = env.c9 / "processed" / "manifest.json"
    with pytest.raises(SystemExit):
        env.run(["--source", "a", "--write-manifest"], reg(a=passing))
    with pytest.raises(SystemExit):
        env.run(["--git-only", "--write-manifest"], reg(a=passing))
    assert not manifest.exists()
    rc, out = env.run(["--all", "--write-manifest"], reg(a=passing, b=stub))
    assert rc == 1 and "manifest not written: run failed" in out and not manifest.exists()
    rc, _ = env.run(["--all", "--write-manifest"], reg(a=passing, b=passing))
    assert rc == 0
    doc = json.loads(manifest.read_text())
    assert doc["generated_at"] == "2026-01-02T03:04:05+00:00"
    assert doc["sources"]["a"]["counts"] == {"rows": 3} and doc["sources"]["b"]["ok"]
    assert [p.name for p in manifest.parent.iterdir()] == ["manifest.json"]


def test_content_guard_skip_and_require(env, tmp_path):
    env.env["STL_DATA_DIR"] = str(tmp_path / "absent")
    rc, out = env.run(["--git-only"], reg(a=passing))
    assert rc == 0 and "CONTENT GUARD SKIPPED" in out
    rc, out = env.run(["--git-only", "--require-content-guard"], reg(a=passing))
    assert rc == 1 and "--require-content-guard" in out


def test_without_grid_skips_grid_and_asserts_no_grid_artifacts(env):
    registry = reg(grid=stub, core=passing)
    rc, out = env.run(["--all", "--without-grid"], registry)
    assert rc == 0 and "PASS without-grid" in out
    proc = env.c9 / "processed" / "core"
    proc.mkdir(parents=True)
    pq.write_table(pa.table({"game_id": ["a"], "grid_game_id": ["b"]}), proc / "core_games.parquet")
    rc, out = env.run(["--all", "--without-grid"], registry)
    assert rc == 1 and "grid column grid_game_id" in out
    (proc / "core_games.parquet").unlink()
    (env.c9 / "processed" / "grid").mkdir()
    rc, out = env.run(["--all", "--without-grid"], registry)
    assert rc == 1 and "processed/grid exists" in out


def test_without_grid_checks_duckdb_views_and_columns(env):
    env.c9.mkdir(parents=True)
    con = duckdb.connect(str(env.c9 / "c9.duckdb"))
    con.execute("create table core_games(game_id varchar)")
    con.execute("create view v_grid_games_clean as select 1 as x")
    con.close()
    rc, out = env.run(["--git-only", "--without-grid"], reg(a=passing))
    assert rc == 1 and "duckdb table/view v_grid_games_clean" in out
    con = duckdb.connect(str(env.c9 / "c9.duckdb"))
    con.execute("drop view v_grid_games_clean")
    con.execute("alter table core_games add column grid_time_delta_s double")
    con.close()
    rc, out = env.run(["--git-only", "--without-grid"], reg(a=passing))
    assert rc == 1 and "duckdb column core_games.grid_time_delta_s" in out
    con = duckdb.connect(str(env.c9 / "c9.duckdb"))
    con.execute("alter table core_games drop column grid_time_delta_s")
    con.close()
    rc, _ = env.run(["--git-only", "--without-grid"], reg(a=passing))
    assert rc == 0


def test_without_grid_conflicts_with_source_grid(env):
    with pytest.raises(SystemExit):
        env.run(["--source", "grid", "--without-grid"], reg(grid=passing))


def test_paths_error_exits_2(env):
    env.env["STL_DATA_DIR"] = str(env.repo / "inside")
    rc, out = env.run(["--git-only"], reg(a=passing))
    assert rc == 2 and "worktree" in out


def test_default_registry_wires_each_source_to_its_package(monkeypatch):
    packages = {
        "grid": "c9data.sources.grid",
        "leaguepedia": "c9data.sources.leaguepedia",
        "gptilt": "c9data.sources.gptilt",
        "oracles_elixir": "c9data.sources.oracles_elixir",
        "cdragon": "c9data.sources.cdragon",
        "core": "c9data.core",
    }
    load = Mock(wraps=import_module)
    monkeypatch.setattr(registry_module, "importlib", SimpleNamespace(import_module=load))
    registry = default_registry()
    assert registry.names == tuple(packages)
    for name, pkg in packages.items():
        validator = registry.validator(name)
        load.assert_not_called()
        validate_name, tables_name = f"{pkg}.validate", f"{pkg}.tables"
        fake_validate = Mock(side_effect=NotImplementedError(f"{name}:validate"))
        fake_specs = Mock(side_effect=NotImplementedError(f"{name}:specs"))
        monkeypatch.setattr(import_module(validate_name), "validate", fake_validate)
        monkeypatch.setattr(import_module(tables_name), "specs", fake_specs)
        ctx = Context(Path("."), Path("."), name)
        with pytest.raises(NotImplementedError, match=f"{name}:validate"):
            validator(ctx)
        fake_validate.assert_called_once_with(ctx)
        load.assert_called_once_with(validate_name)
        with pytest.raises(NotImplementedError, match=f"{name}:specs"):
            registry.specs(name)
        fake_specs.assert_called_once_with()
        assert load.call_args_list == [call(validate_name), call(tables_name)]
        load.reset_mock()


def test_registry_specs_missing_registration():
    with pytest.raises(NotImplementedError, match="no table specs registered for a"):
        reg(a=passing).specs("a")
