import datetime as dt
import importlib.util
import json
import re
import sys
import types
from pathlib import Path

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from c9data.validation import SourceReport
from c9data.registry import Context, Registry, default_registry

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
        self.lines: list[str] = []

    def run(self, mod, argv, registry):
        rc = mod.main(argv, registry=registry, repo_root=self.repo, env=self.env, out=self.lines.append, now=lambda: NOW)
        return rc, "\n".join(self.lines)


@pytest.fixture
def env(tmp_path, repo, stl_dir, stage_files):
    stage_files(repo, {"a.md": "x\n"})
    return Env(tmp_path, repo, stl_dir)


def reg(**validators):
    return Registry(validators)


def test_source_stub_fails(validate_mod, env):
    rc, out = env.run(validate_mod, ["--source", "a"], reg(a=stub))
    assert rc == 1 and "not implemented" in out and "RESULT FAIL" in out


def test_source_passing(validate_mod, env):
    rc, out = env.run(validate_mod, ["--source", "a"], reg(a=passing, b=stub))
    assert rc == 0 and "PASS a" in out and "PASS git guard" in out


def test_git_only(validate_mod, env):
    rc, out = env.run(validate_mod, ["--git-only"], reg(a=stub))
    assert rc == 0 and "RESULT OK" in out


def test_git_guard_failure_exits_nonzero(validate_mod, env, stage_files):
    stage_files(env.repo, {"x.zst": b"\0"})
    rc, out = env.run(validate_mod, ["--git-only"], reg(a=passing))
    assert rc == 1 and "forbidden file type" in out


def test_all_with_one_stub_fails(validate_mod, env):
    rc, _ = env.run(validate_mod, ["--all"], reg(a=passing, b=stub))
    assert rc == 1
    env.lines.clear()
    rc, _ = env.run(validate_mod, ["--all"], reg(a=passing, b=passing))
    assert rc == 0


def test_manifest_written_only_with_all_and_success(validate_mod, env):
    manifest = env.c9 / "processed" / "manifest.json"
    with pytest.raises(SystemExit):
        env.run(validate_mod, ["--source", "a", "--write-manifest"], reg(a=passing))
    with pytest.raises(SystemExit):
        env.run(validate_mod, ["--git-only", "--write-manifest"], reg(a=passing))
    assert not manifest.exists()
    rc, _ = env.run(validate_mod, ["--all", "--write-manifest"], reg(a=passing, b=stub))
    assert rc == 1 and not manifest.exists()
    rc, _ = env.run(validate_mod, ["--all", "--write-manifest"], reg(a=passing, b=passing))
    assert rc == 0
    doc = json.loads(manifest.read_text())
    assert doc["generated_at"] == "2026-01-02T03:04:05+00:00"
    assert doc["sources"]["a"]["counts"] == {"rows": 3} and doc["sources"]["b"]["ok"]
    assert [p.name for p in manifest.parent.iterdir()] == ["manifest.json"]


def test_content_guard_skip_and_require(validate_mod, env, tmp_path):
    env.env["STL_DATA_DIR"] = str(tmp_path / "absent")
    rc, out = env.run(validate_mod, ["--git-only"], reg(a=passing))
    assert rc == 0 and "CONTENT GUARD SKIPPED" in out
    env.lines.clear()
    rc, out = env.run(validate_mod, ["--git-only", "--require-content-guard"], reg(a=passing))
    assert rc == 1 and "--require-content-guard" in out


def test_without_grid_skips_grid_and_asserts_no_grid_artifacts(validate_mod, env):
    registry = reg(grid=stub, core=passing)
    rc, out = env.run(validate_mod, ["--all", "--without-grid"], registry)
    assert rc == 0 and "PASS without-grid" in out
    proc = env.c9 / "processed" / "core"
    proc.mkdir(parents=True)
    pq.write_table(pa.table({"game_id": ["a"], "grid_game_id": ["b"]}), proc / "core_games.parquet")
    env.lines.clear()
    rc, out = env.run(validate_mod, ["--all", "--without-grid"], registry)
    assert rc == 1 and "grid column grid_game_id" in out
    (proc / "core_games.parquet").unlink()
    (env.c9 / "processed" / "grid").mkdir()
    env.lines.clear()
    rc, out = env.run(validate_mod, ["--all", "--without-grid"], registry)
    assert rc == 1 and "processed/grid exists" in out


def test_without_grid_checks_duckdb_views_and_columns(validate_mod, env):
    env.c9.mkdir(parents=True)
    con = duckdb.connect(str(env.c9 / "c9.duckdb"))
    con.execute("create table core_games(game_id varchar)")
    con.execute("create view v_grid_games_clean as select 1 as x")
    con.close()
    rc, out = env.run(validate_mod, ["--git-only", "--without-grid"], reg(a=passing))
    assert rc == 1 and "duckdb table/view v_grid_games_clean" in out
    con = duckdb.connect(str(env.c9 / "c9.duckdb"))
    con.execute("drop view v_grid_games_clean")
    con.execute("alter table core_games add column grid_time_delta_s double")
    con.close()
    env.lines.clear()
    rc, out = env.run(validate_mod, ["--git-only", "--without-grid"], reg(a=passing))
    assert rc == 1 and "duckdb column core_games.grid_time_delta_s" in out
    con = duckdb.connect(str(env.c9 / "c9.duckdb"))
    con.execute("alter table core_games drop column grid_time_delta_s")
    con.close()
    env.lines.clear()
    rc, _ = env.run(validate_mod, ["--git-only", "--without-grid"], reg(a=passing))
    assert rc == 0


def test_without_grid_conflicts_with_source_grid(validate_mod, env):
    with pytest.raises(SystemExit):
        env.run(validate_mod, ["--source", "grid", "--without-grid"], reg(grid=passing))


def test_paths_error_exits_2(validate_mod, env, tmp_path):
    env.env["STL_DATA_DIR"] = str(env.repo / "inside")
    rc, out = env.run(validate_mod, ["--git-only"], reg(a=passing))
    assert rc == 2 and "worktree" in out


STUB_VALIDATE = (
    "from c9data.validation import SourceReport\n"
    "from c9data.registry import Context\n"
    "\n"
    "def validate(ctx: Context) -> SourceReport:\n"
    "    raise NotImplementedError('stub: validate not implemented yet')\n"
)
STUB_TABLES = (
    "from c9data.tables import TableSpec\n"
    "\n"
    "def specs() -> list[TableSpec]:\n"
    "    raise NotImplementedError('stub: tables not implemented yet')\n"
)


def load_stub_module(tmp_path, name, source):
    """Load a stub module from a file for a fixture registry. default_registry() imports by name instead."""
    f = tmp_path / f"{name}.py"
    f.write_text(source)
    spec = importlib.util.spec_from_file_location(f"fixture_{name}", f)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


DEFAULT_PACKAGES = {
    "grid": "c9data.sources.grid",
    "leaguepedia": "c9data.sources.leaguepedia",
    "gptilt": "c9data.sources.gptilt",
    "oracles_elixir": "c9data.sources.oracles_elixir",
    "cdragon": "c9data.sources.cdragon",
    "core": "c9data.core",
}


def test_default_registry_lists_sources():
    assert default_registry().names == ("grid", "leaguepedia", "gptilt", "oracles_elixir", "cdragon", "core")


def inject_stub_package(monkeypatch, name, pkg):
    """Put validate/tables stubs for `name` into sys.modules under `pkg`; each raises a tagged NotImplementedError."""
    validate_mod = types.ModuleType(f"{pkg}.validate")

    def validate(ctx):
        raise NotImplementedError(f"injected:{name}:validate")

    validate_mod.validate = validate
    tables_mod = types.ModuleType(f"{pkg}.tables")

    def specs():
        raise NotImplementedError(f"injected:{name}:specs")

    tables_mod.specs = specs
    monkeypatch.setitem(sys.modules, f"{pkg}.validate", validate_mod)
    monkeypatch.setitem(sys.modules, f"{pkg}.tables", tables_mod)


def test_default_registry_wires_each_source_to_its_package(monkeypatch):
    # Real lazy import path of default_registry(), fed injected stubs instead of the in-repo stubs.
    # Stays green after W2 replaces them; fails if the package mapping in registry._MODULES breaks.
    assert tuple(DEFAULT_PACKAGES) == default_registry().names
    for name, pkg in DEFAULT_PACKAGES.items():
        inject_stub_package(monkeypatch, name, pkg)
    registry = default_registry()
    for name in DEFAULT_PACKAGES:
        with pytest.raises(NotImplementedError, match=re.escape(f"injected:{name}:validate")):
            registry.validator(name)(Context(Path("."), Path("."), name))
        with pytest.raises(NotImplementedError, match=re.escape(f"injected:{name}:specs")):
            registry.specs(name)


def test_stub_module_fails_source_and_all(validate_mod, env, tmp_path):
    # Fixture registry, not default_registry(): stays green after W2 replaces the real stubs.
    stub_validate = load_stub_module(tmp_path, "stub_validate", STUB_VALIDATE).validate
    stub_specs = load_stub_module(tmp_path, "stub_tables", STUB_TABLES).specs
    registry = Registry({"stubsrc": stub_validate, "a": passing}, {"stubsrc": stub_specs})
    with pytest.raises(NotImplementedError):
        registry.specs("stubsrc")
    with pytest.raises(NotImplementedError):
        registry.specs("a")
    rc, out = env.run(validate_mod, ["--source", "stubsrc"], registry)
    assert rc == 1 and "stubsrc: not implemented" in out and "RESULT FAIL" in out
    env.lines.clear()
    rc, out = env.run(validate_mod, ["--all"], registry)
    assert rc == 1 and "stubsrc: not implemented" in out and "PASS a" in out and "RESULT FAIL" in out
