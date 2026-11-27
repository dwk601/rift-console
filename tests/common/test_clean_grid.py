import os
import subprocess
import sys
from pathlib import Path
from time import monotonic, sleep

import duckdb
import pytest

from c9data.core.build import build_core
from c9data.core.duck import build_duckdb
from c9data.etl.loader import lock_reload, reload_dataset
from c9data.etl.target import connect_target
from c9data.registry import SOURCES, default_registry
from c9data.tables import write_table
from tests.core.core_synthetic import build_tree
from tests.etl.pg_target import provision_test_db

REPO = Path(__file__).resolve().parents[2]


def _environment(data):
    env = {k: os.environ[k] for k in ("PATH", "HOME") if k in os.environ}
    return env | {"C9_DATA_DIR": str(data), "STL_DATA_DIR": str(data.parent / "stl"), "PYTHONDONTWRITEBYTECODE": "1"}


def _run(args, data, dsn=None):
    env = _environment(data)
    if dsn is not None:
        env["C9_POSTGRES_DSN"] = dsn
    return subprocess.run(args, cwd=REPO, env=env, capture_output=True, text=True, timeout=45)


def _make():
    return ["make", "clean-grid", f"RUN={sys.executable}"]


def _snapshot(root):
    return {p.relative_to(root): (p.stat().st_mtime_ns, p.read_bytes()) for p in root.rglob("*") if p.is_file()}


@pytest.fixture
def seeded(tmp_path):
    data = tmp_path / "data"
    processed = data / "processed"
    build_tree(processed)
    for source in SOURCES:
        if source != "core":
            for spec in default_registry().specs(source):
                if not (processed / source / f"{spec.name}.parquet").exists():
                    write_table(spec, [], processed / source)
    build_core(processed)
    build_duckdb(data)
    (processed / "manifest.json").write_text("synthetic GRID manifest")
    (data / "raw").mkdir()
    (data / "raw" / "keep").write_text("untouched raw data")
    with provision_test_db() as db:
        with connect_target(db.dsn) as conn:
            reload_dataset(conn, data)
        db.admin("""
            SET ROLE c9_app;
            CREATE TABLE app.saved (id int);
            INSERT INTO app.saved VALUES (8);
        """)
        assert db.admin("SELECT count(*) FROM dataset.v_grid_games_clean;") == "1"
        assert db.admin("SELECT count(*) FROM grid.core_team_aliases;") == "8"
        assert db.admin("SELECT count(*) FROM grid.core_champion_aliases;") == "20"
        yield db, data


def _counts(db):
    return dict((name, int(n)) for name, n in (
        row.split("|") for row in db.admin("SELECT * FROM dataset.v_row_counts;").splitlines()
    ))


def _no_grid_counts(db):
    counts = {name: n for name, n in _counts(db).items() if not name.startswith("grid_")}
    counts["core_team_aliases"] -= 8
    counts["core_champion_aliases"] -= 20
    return counts


def _assert_postgres_purged(db):
    assert db.admin("""
        SELECT NOT EXISTS (SELECT FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
                           WHERE n.nspname = 'grid'),
               NOT EXISTS (SELECT FROM information_schema.columns WHERE table_schema = 'dataset'
                           AND column_name ~ '(^|_)grid(_|$)'),
               to_regclass('dataset.v_grid_games_clean') IS NULL,
               NOT EXISTS (SELECT FROM dataset.core_team_aliases WHERE source = 'grid'),
               NOT EXISTS (SELECT FROM dataset.core_champion_aliases WHERE source = 'grid');
        SELECT id FROM app.saved;
    """) == "t|t|t|t|t\n8"


def test_make_clean_grid_purges_then_rebuilds_and_reloads(seeded):
    db, data = seeded
    expected = _no_grid_counts(db)
    db.admin(f"SET ROLE {db.name}; DELETE FROM dataset.lp_games;")
    before = _snapshot(data)
    result = _run(_make(), data, db.dsn)
    assert result.returncode == 0, result.stderr
    assert f"{len(expected)} tables, {sum(expected.values())} rows verified without GRID" in result.stdout
    assert _counts(db) == expected
    _assert_postgres_purged(db)
    with duckdb.connect(str(data / "c9.duckdb"), read_only=True) as source:
        assert dict(source.execute("SELECT * FROM v_row_counts").fetchall()) == expected
        assert source.execute("""
            SELECT count(*) FROM information_schema.columns
            WHERE table_name LIKE 'grid_%' OR table_name = 'v_grid_games_clean'
               OR regexp_matches(column_name, '(^|_)grid(_|$)')
        """).fetchone() == (0,)
        for aliases in ("core_team_aliases", "core_champion_aliases"):
            assert source.execute(f"SELECT count(*) FROM {aliases} WHERE source = 'grid'").fetchone() == (0,)
    after = _snapshot(data)
    assert not (data / "processed/grid").exists()
    assert not (data / "processed/manifest.json").exists()
    inputs = [p for p in before if not (p.parts[:2] in {("processed", "grid"), ("processed", "core")}
                                       or p.name in {"c9.duckdb", "manifest.json"})]
    assert {p: after[p] for p in inputs} == {p: before[p] for p in inputs}


@pytest.mark.parametrize("blocker", ["view", "foreign key", "path", "missing target", "unmarked target"])
def test_make_clean_grid_refuses_without_deleting(seeded, tmp_path, blocker):
    db, data = seeded
    dsn = db.dsn
    if blocker == "view":
        db.admin("CREATE VIEW app.saved_crosswalk AS SELECT game_id, grid_game_id FROM dataset.core_games;")
    elif blocker == "foreign key":
        db.admin("""
            CREATE TABLE app.saved_game (game_id dataset.game_id REFERENCES dataset.core_games_base);
            INSERT INTO app.saved_game VALUES ('lpg0');
        """)
    elif blocker == "path":
        outside = tmp_path / "outside"
        (data / "processed/grid").rename(outside)
        (data / "processed/grid").symlink_to(outside, target_is_directory=True)
    elif blocker == "missing target":
        dsn = None
    counts = _counts(db)
    before = _snapshot(tmp_path)
    if blocker == "unmarked target":
        with provision_test_db(legacy=True) as wrong:
            result = _run(_make(), data, wrong.dsn)
            assert wrong.admin("SELECT to_regclass('dataset.core_games') IS NULL;") == "t"
    else:
        result = _run(_make(), data, dsn)
    assert result.returncode != 0
    reason = {"path": "Unsafe local dataset path", "missing target": "Set C9_POSTGRES_DSN",
              "unmarked target": "protected storage marker"}.get(blocker, "Remove external dependencies")
    assert reason in result.stderr
    assert _snapshot(tmp_path) == before
    assert _counts(db) == counts
    assert db.admin("SELECT count(*) FROM dataset.v_grid_games_clean; SELECT id FROM app.saved;") == "1\n8"
    if blocker == "view":
        assert db.admin("SELECT grid_game_id FROM app.saved_crosswalk WHERE game_id = 'lpg0';") == "gg0"
    if blocker == "foreign key":
        assert db.admin("SELECT game_id FROM app.saved_game;") == "lpg0"


@pytest.mark.parametrize("stage", ["core", "duckdb", "reload"])
def test_purge_remains_committed_if_rebuild_or_reload_fails(seeded, stage):
    db, data = seeded
    lp_games = data / "processed/leaguepedia/lp_games.parquet"
    cd_perks = data / "processed/cdragon/cdragon_perks.parquet"
    if stage == "core":
        lp_games.write_bytes(b"invalid parquet")
    elif stage == "duckdb":
        cd_perks.write_bytes(b"invalid parquet")
    else:
        cd_perks.unlink()
    expected = _no_grid_counts(db)
    result = _run(_make(), data, db.dsn)
    assert result.returncode != 0
    assert "PostgreSQL GRID purge committed; local rebuild or reload failed" in result.stderr
    _assert_postgres_purged(db)
    assert _counts(db) == expected
    assert not list(data.glob(".c9.duckdb.*"))
    assert not (data / "processed/grid").exists()
    assert not (data / "processed/manifest.json").exists()
    assert (data / "c9.duckdb").exists() == (stage == "reload")
    assert (data / "processed/core/core_games.parquet").exists() == (stage != "core")


def test_make_clean_grid_waits_for_reload(seeded):
    db, data = seeded
    env = _environment(data) | {"C9_POSTGRES_DSN": db.dsn}
    before = _snapshot(data)
    with connect_target(db.dsn) as conn, subprocess.Popen(
        _make(), cwd=REPO, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    ) as pending:
        try:
            with conn.transaction():
                lock_reload(conn)
                deadline = monotonic() + 15
                while db.admin("""
                    SELECT EXISTS (SELECT FROM pg_stat_activity WHERE datname = current_database()
                                   AND wait_event_type = 'Lock' AND wait_event = 'advisory');
                """) != "t":
                    assert pending.poll() is None and monotonic() < deadline, "purge did not wait for the reload lock"
                    sleep(0.05)
                assert _snapshot(data) == before
            _, stderr = pending.communicate(timeout=45)
            assert pending.returncode == 0, stderr
        finally:
            if pending.poll() is None:
                pending.kill()
                pending.communicate(timeout=5)
    _assert_postgres_purged(db)


def test_clean_grid_help_and_missing_yes_do_nothing(tmp_path):
    grid = tmp_path / "data" / "processed" / "grid"
    grid.mkdir(parents=True)
    (grid / "x.parquet").write_bytes(b"x")
    before = _snapshot(tmp_path)
    args = [sys.executable, "scripts/clean_grid.py"]
    result = _run([*args, "--help"], tmp_path / "data")
    assert result.returncode == 0 and "usage" in result.stdout.lower() and "--yes" in result.stdout
    result = _run(args, tmp_path / "data")
    assert result.returncode == 2 and "--yes" in result.stderr
    assert _snapshot(tmp_path) == before


def test_make_samples_help_does_nothing(tmp_path):
    before = sorted((p.name, p.stat().st_mtime_ns) for p in (REPO / "data" / "samples").glob("*"))
    result = _run([sys.executable, "scripts/make_samples.py", "--help"], tmp_path / "data")
    assert result.returncode == 0 and "usage" in result.stdout.lower()
    assert before == sorted((p.name, p.stat().st_mtime_ns) for p in (REPO / "data" / "samples").glob("*"))


def test_make_all_stays_ordered_under_parallel_jobs(tmp_path):
    order = tmp_path / "order.txt"
    rec = tmp_path / "rec.sh"
    rec.write_text(
        "#!/bin/sh\n"
        'case "$1" in\n'
        "*fetch_grid*) sleep 0.6;; *fetch_leaguepedia*) sleep 0.5;; *fetch_gptilt*) sleep 0.4;;\n"
        "*fetch_oracles*) sleep 0.3;; *fetch_cdragon*) sleep 0.2;; *build_core*) sleep 0.1;; esac\n"
        f'basename "$1" >> {order}\n'
    )
    rec.chmod(0o755)
    result = _run(["make", "-j8", "all", f"RUN={rec}"], tmp_path / "data")
    assert result.returncode == 0, result.stderr
    assert order.read_text().split() == [
        "fetch_grid.py", "fetch_leaguepedia.py", "fetch_gptilt.py", "fetch_oracles_elixir.py",
        "fetch_cdragon.py", "build_core.py", "build_duckdb.py", "validate.py",
    ]
