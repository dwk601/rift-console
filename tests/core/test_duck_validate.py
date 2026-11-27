import importlib.util
import subprocess
import sys
from pathlib import Path

import duckdb
import pyarrow.parquet as pq
import pytest
from core_synthetic import N_GAMES, build_tree, spec

from c9data.core.build import build_core
from c9data.core.duck import build_duckdb
from c9data.core.validate import validate
from c9data.sources.cdragon import tables as cd
from c9data.sources.gptilt import tables as gp
from c9data.registry import Context
from c9data.tables import write_table

REPO = Path(__file__).resolve().parents[2]


def script(name):
    spec = importlib.util.spec_from_file_location(name, REPO / "scripts" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def make(tmp_path, *, grid=True, flaws=False, **kw):
    c9 = tmp_path / "c9"
    build_tree(c9 / "processed", grid=grid, flaws=flaws, extra_grid_games=0, **kw)
    build_core(c9 / "processed", with_grid=grid)
    build_duckdb(c9, with_grid=grid)
    return c9


def run(c9):
    return validate(Context(c9, c9.parent / "stl", "core"))


def failed(rep):
    return [c.name for c in rep.checks if not c.ok]


def test_duckdb_views_absolute_paths_and_counts(tmp_path):
    c9 = make(tmp_path)
    con = duckdb.connect(str(c9 / "c9.duckdb"), read_only=True)
    counts = dict(con.execute("select table_name, row_count from v_row_counts").fetchall())
    assert counts["core_games"] == N_GAMES and counts["lp_games"] == N_GAMES and counts["grid_games"] == N_GAMES - 1
    sql = " ".join(s for (s,) in con.execute("select sql from duckdb_views() where not internal").fetchall())
    assert "read_parquet('/" in sql and "read_parquet('processed" not in sql and "read_parquet('./" not in sql
    assert con.execute("select count(*) from v_grid_games_clean").fetchone()[0] == N_GAMES - 1
    con.close()
    assert not list(c9.glob(".c9.duckdb*"))


def test_clean_view_excludes_flawed_games(tmp_path):
    c9 = make(tmp_path, flaws=True)
    con = duckdb.connect(str(c9 / "c9.duckdb"), read_only=True)
    assert con.execute("select count(*) from v_grid_games_clean").fetchone()[0] == 1  # games 1, 2, 3 are flawed
    con.close()


def test_duckdb_opens_from_another_working_directory(tmp_path):
    c9 = make(tmp_path)
    code = "import duckdb,sys;c=duckdb.connect(sys.argv[1],read_only=True);print(c.execute('select count(*) from v_row_counts').fetchone()[0])"
    other = tmp_path / "elsewhere"
    other.mkdir()
    r = subprocess.run([sys.executable, "-c", code, str(c9 / "c9.duckdb")], cwd=other, capture_output=True, text=True)
    assert r.returncode == 0 and int(r.stdout) > 10


def test_without_grid_database_has_no_grid_view_or_clean_view(tmp_path):
    c9 = make(tmp_path)
    build_duckdb(c9, with_grid=False)
    con = duckdb.connect(str(c9 / "c9.duckdb"), read_only=True)
    names = [n for (n,) in con.execute("select view_name from duckdb_views() where not internal").fetchall()]
    assert names and not [n for n in names if "grid" in n]
    sql = " ".join(s for (s,) in con.execute("select sql from duckdb_views() where not internal").fetchall())
    assert "grid_games" not in sql and "/grid/" not in sql
    con.close()


def test_build_duckdb_is_regenerated_each_time(tmp_path):
    c9 = make(tmp_path)
    (c9 / "processed" / "core" / "core_teams.parquet").unlink()
    counts = build_duckdb(c9)
    assert "core_teams" not in counts


def test_validate_passes_on_a_clean_tree(tmp_path):
    rep = run(make(tmp_path))
    assert failed(rep) == []
    assert rep.counts["core_games"] == N_GAMES


def test_validate_flags_bad_grid_games(tmp_path):
    rep = run(make(tmp_path, flaws=True))
    assert any("winners agree" in n for n in failed(rep))


def test_validate_passes_without_grid(tmp_path):
    import shutil

    c9 = make(tmp_path)
    shutil.rmtree(c9 / "processed" / "grid")
    build_core(c9 / "processed", with_grid=False)
    build_duckdb(c9, with_grid=False)
    assert failed(run(c9)) == []
    assert not any("GRID" in c.name and not c.ok for c in run(c9).checks)


def test_validate_requires_core_to_match_grid_presence(tmp_path):
    import shutil

    c9 = make(tmp_path)
    shutil.rmtree(c9 / "processed" / "grid")
    assert "GRID presence matches how core was built" in failed(run(c9))


def test_validate_catches_missing_patch_with_hint(tmp_path):
    c9 = make(tmp_path)
    t = pq.read_table(c9 / "processed" / "cdragon" / "cdragon_champions.parquet").to_pylist()
    write_table(spec(cd, "cdragon_champions"), [r for r in t if r["patch"] != "15.1"], c9 / "processed" / "cdragon")
    rep = run(c9)
    bad = [c for c in rep.checks if not c.ok and "resolves to a cdragon" in c.name]
    assert bad and "--patches" in bad[0].detail


def test_validate_catches_ambiguous_alias_and_stale_db(tmp_path):
    c9 = make(tmp_path)
    core = c9 / "processed" / "core"
    from c9data.core import tables as T

    rows = pq.read_table(core / "core_team_aliases.parquet").to_pylist()
    other = next(r for r in rows if r["alias"] == "Team 1")
    rows.append(dict(other, source="gptilt", alias_kind="name", alias="TEAM 0", team_key=other["team_key"]))  # same name as Team 0, other team
    write_table(T.TEAM_ALIASES, rows, core)
    assert "each team alias maps to exactly one team" in failed(run(c9))


def test_validate_catches_a_database_that_misses_a_parquet_file(tmp_path):
    c9 = make(tmp_path)
    import shutil

    shutil.copy(c9 / "processed" / "leaguepedia" / "lp_games.parquet", c9 / "processed" / "leaguepedia" / "lp_extra.parquet")
    assert any("v_row_counts" in n for n in failed(run(c9)))


def test_validate_rejects_wrong_crosswalk_key_then_accepts_partial_coverage(tmp_path):
    from c9data.core import tables as T

    c9 = make(tmp_path, grid=False)
    processed = c9 / "processed"
    core = processed / "core"
    games = pq.read_table(core / "core_games.parquet").to_pylist()
    games[0]["gptilt_game_id"] = games[1]["gptilt_game_id"]
    write_table(next(sp for sp in T.specs_for(with_grid=False) if sp.name == "core_games"), games, core)
    assert "core crosswalk keys agree with the source games" in failed(run(c9))

    p = processed / "gptilt"
    g = pq.read_table(p / "gptilt_games.parquet").to_pylist()
    write_table(spec(gp, "gptilt_games"), g[:-1], p)
    build_core(processed, with_grid=False)
    build_duckdb(c9, with_grid=False)
    assert failed(run(c9)) == []


def test_validate_rejects_a_fabricated_grid_agreement_flag(tmp_path):
    from c9data.core import tables as T

    c9 = make(tmp_path)
    core = c9 / "processed" / "core"
    games = pq.read_table(core / "core_games.parquet").to_pylist()
    matched = next(g for g in games if g["grid_game_id"])
    matched["grid_picks_agree"] = not matched["grid_picks_agree"]
    write_table(T.GAMES, games, core)
    assert "GRID series and agreement flags reflect source games" in failed(run(c9))


def test_build_scripts_run_end_to_end_and_without_grid(tmp_path):
    c9 = tmp_path / "c9"
    build_tree(c9 / "processed", flaws=False, extra_grid_games=0)
    env = {"C9_DATA_DIR": str(c9), "STL_DATA_DIR": str(tmp_path / "stl")}
    core, duck = script("build_core"), script("build_duckdb")
    assert core.main([], env=env) == 0 and duck.main([], env=env) == 0
    assert (c9 / "c9.duckdb").is_file()
    import shutil

    shutil.rmtree(c9 / "processed" / "grid")
    assert core.main(["--without-grid", "--no-player-crosswalk"], env=env) == 0
    assert duck.main(["--without-grid"], env=env) == 0
    assert not (c9 / "processed" / "core" / "core_game_participants.parquet").exists()
    assert "grid_game_id" not in pq.read_schema(c9 / "processed" / "core" / "core_games.parquet").names


def test_build_core_script_reports_failure(tmp_path, capsys):
    c9 = tmp_path / "c9"
    env = {"C9_DATA_DIR": str(c9), "STL_DATA_DIR": str(tmp_path / "stl")}
    assert script("build_core").main([], env=env) == 1
    assert "FAIL core" in capsys.readouterr().out
