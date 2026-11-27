from __future__ import annotations

import os
import shutil
import subprocess
import sys
from contextlib import closing
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from time import monotonic, sleep

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq
import psycopg
import pytest
from psycopg.conninfo import conninfo_to_dict
from psycopg.sql import SQL, Identifier

from c9data import dbconn
from c9data.core.duck import build_duckdb
from c9data.core.tables import specs_for
from c9data.etl.loader import ReloadError, lock_reload, reload_dataset
from c9data.etl.target import connect_target
from c9data.registry import SOURCES, default_registry
from c9data.tables import write_table

_REPO = Path(__file__).resolve().parents[2]
_N_GAMES = 2051


def _build(root, *, grid=True, players=True, game="synthetic-first", reporting=False):
    registry = default_registry()
    counts = {}
    rows = {
        "core_games": [dict(game_id=game, winner_side="blue", blue_team_key="team-key",
                            blue_team_name="not-the-team-key", patch="15.1", patch_major=15, patch_minor=1,
                            datetime_utc=datetime(2026, 1, 3, 10, 5, 0, 123456, UTC))],
        "core_team_aliases": [dict(source="leaguepedia", alias_kind="name", alias="Team label", team_key="team-key")],
        "core_champion_aliases": [dict(source="leaguepedia", alias="Champion label", champion_id=23)],
        "core_game_participants": [dict(game_id=game, side="blue", champion_id=23, lp_player_handle="Practice")],
        "lp_games": [dict(game_id=game, winner=1)],
        "oe_games": [dict(game_id="synthetic-oe", winner_side="Red", league="Test", year=2026,
                          playoffs=False, game_date=datetime(2026, 1, 3, tzinfo=UTC), game_number=1,
                          data_complete=True, game_length_s=1800, blue_team_id="test-blue", red_team_id="test-red",
                          winner_team_id="test-red", source_file_year=2026)],
    }
    rows["core_games"].extend(dict(game_id=f"synthetic-extra-{i}") for i in range(_N_GAMES - 1))
    if reporting:
        rows["core_games"][0].update(overview_page="Practice Stage", year=2026, is_lck=True,
                                     red_team_key="practice-opponent", winner_team_key="team-key",
                                     oe_game_id="synthetic-oe", match_id="practice-match", n_game_in_match=1)
        rows["core_game_participants"][0].update(team_key="team-key", role="top")
        rows["lp_matches"] = [dict(match_id="practice-match", winner=1, best_of=1,
                                   team1_score=1, team2_score=0)]
        rows["oe_game_teams"] = [dict(game_id="synthetic-oe", side="Blue", team_id="team-key",
                                     team_name="Practice Team", win=True, golddiffat10=100)]
        rows["core_champion_aliases"].extend([
            dict(source="oracles_elixir", alias="OE champion", champion_id=23),
            dict(source="oracles_elixir", alias="Other champion", champion_id=24),
        ])
        rows["oe_game_players"] = [
            dict(game_id="synthetic-oe", participant_id=i, side=side, position=position,
                 player_id=f"synthetic-oe-player-{i}", player_handle=f"Practice{i}",
                 team_id=team, team_name="Synthetic Team", champion=champion, win=side == "Blue",
                 kills=kills, deaths=deaths, assists=assists)
            for i, side, position, team, champion, kills, deaths, assists in (
                (1, "Blue", "top", "team-key", "OE champion", 4, 2, 7),
                (2, "Blue", "mid", "team-key", "Other champion", 9, 0, 3),
                (6, "Red", "top", "practice-opponent", "OE champion", 2, 4, 1),
            )
        ]
    if grid:
        rows["core_games"][0].update(grid_game_id="synthetic-grid", grid_picks_agree=True, grid_winner_agree=True,
                                    grid_time_delta_s=-0.125)
        rows["core_team_aliases"].append(dict(source="grid", alias_kind="id", alias="synthetic-team",
                                             team_key="team-key"))
        rows["core_champion_aliases"].append(dict(source="grid", alias="Other label", champion_id=23))
        rows["core_game_participants"][0]["grid_player_id"] = "synthetic-player"
        rows["grid_games"] = [dict(game_id="synthetic-grid", series_id="synthetic-series", finished=True,
                                  series_valid=True, n_players_with_character=10)]
        if reporting:
            rows["core_team_aliases"].append(dict(source="grid", alias_kind="id", alias="synthetic-opponent",
                                                 team_key="practice-opponent"))
            rows["core_games"][1].update(grid_game_id="synthetic-dirty", grid_picks_agree=False,
                                         grid_winner_agree=True, blue_team_key="team-key",
                                         red_team_key="practice-opponent", winner_team_key="team-key",
                                         year=2026, is_lck=True, patch="15.2", patch_major=15, patch_minor=2)
            rows["grid_games"].append(dict(rows["grid_games"][0], game_id="synthetic-dirty"))
            rows["grid_structure_events"] = [
                dict(event_id=f"synthetic-structure-{i}", series_id="synthetic-series", game_id=gid,
                     clock_seconds=clock, team_id=actor, structure_type=kind, structure_side=side)
                for i, (gid, clock, actor, kind, side) in enumerate((
                    ("synthetic-grid", 900, "synthetic-team", "tower", "red"),
                    ("synthetic-grid", 480, "synthetic-team", "tower", "red"),
                    ("synthetic-grid", 720, "synthetic-opponent", "fortifier", "blue"),
                    ("synthetic-grid", None, "synthetic-unmapped-actor", "base", "red"),
                    ("synthetic-dirty", 180, "synthetic-team", "tower", "red"),
                ))
            ]
    for source in SOURCES:
        if source == "grid" and not grid:
            continue
        specs = specs_for(with_grid=grid, player_crosswalk=players) if source == "core" else registry.specs(source)
        for spec in specs:
            records = rows.get(spec.name, [])
            write_table(spec, records, root / "processed" / source)
            counts[spec.name] = len(records)
    build_duckdb(root, with_grid=grid)
    return counts


def _environment(db, root):
    env = {**os.environ, "C9_POSTGRES_DSN": db.dsn, "C9_DATA_DIR": str(root), "UV_OFFLINE": "1"}
    env.pop("C9_TARGET_PROFILE", None)
    return env


def _drive(db, root, *args, make=False, wrong_target=False, packaged_bin=None):
    env = _environment(db, root)
    if wrong_target:
        env["C9_POSTGRES_DSN"] = "not-a-dsn-with-synthetic-secret"
    if packaged_bin is not None:
        env["PATH"] = f"{packaged_bin}{os.pathsep}{os.defpath}"
        command = ["make", "etl", f"RUN={sys.executable}"]
    else:
        command = ["make", "etl"] if make else ["uv", "run", "c9-etl", *args]
    result = subprocess.run(command, cwd=_REPO, env=env, capture_output=True, text=True, timeout=45)
    if wrong_target:
        assert "synthetic-secret" not in result.stderr + result.stdout
    return result


def _files(root):
    return {p.relative_to(root): (p.stat().st_mtime_ns, p.read_bytes()) for p in root.rglob("*") if p.is_file()}


def _counts(db):
    rows = db.admin("SELECT * FROM dataset.v_row_counts ORDER BY table_name;").splitlines()
    return {name: int(n) for name, n in (line.split("|") for line in rows)}


def _logical_state(db, names):
    return db.admin("".join(
        f"SELECT '{name}', md5(string_agg(row, '\\n' ORDER BY row COLLATE \"C\")) "
        f"FROM (SELECT to_jsonb(r)::text AS row FROM dataset.{name} r) rows;"
        for name in sorted(names)
    ))


def test_make_etl_and_cli_repeat_then_load_no_grid(target_db, tmp_path):
    full, plain = tmp_path / "full", tmp_path / "plain"
    expected = _build(full)
    baseline = _files(full)
    target_db.admin("SET ROLE c9_app; CREATE TABLE app.saved (id int); INSERT INTO app.saved VALUES (8);")
    first = _drive(target_db, full, make=True)
    assert first.returncode == 0, first.stderr
    assert f"ETL OK: {len(expected)} tables, {sum(expected.values())} rows verified." in first.stdout
    assert _counts(target_db) == expected
    observed = """
        SELECT g.lp_game_id, g.blue_team_key, g.grid_time_delta_s, c.blue_team_name,
               l.winner, o.winner_side, p.champion_id, p.grid_player_id, c.patch,
               c.datetime_utc AT TIME ZONE 'UTC'
        FROM dataset.v_grid_games_clean g
        JOIN dataset.core_games c ON c.game_id = g.lp_game_id
        JOIN dataset.lp_games l ON l.game_id = c.game_id
        JOIN dataset.core_game_participants p ON p.game_id = c.game_id
        CROSS JOIN dataset.oe_games o;
    """
    assert target_db.admin(observed) == (
        "synthetic-first|team-key|-0.125|not-the-team-key|blue|red|23|synthetic-player|15.1|2026-01-03 10:05:00.123456"
    )
    assert target_db.admin("SELECT source FROM grid.core_team_aliases;") == "grid"
    assert target_db.admin("SELECT source FROM dataset.core_team_aliases_base;") == "leaguepedia"
    assert target_db.admin("SELECT source FROM grid.core_champion_aliases;") == "grid"
    assert target_db.admin("SELECT source FROM dataset.core_champion_aliases_base;") == "leaguepedia"
    oid = target_db.admin("SELECT 'dataset.core_games_base'::regclass::oid;")
    logical_state = _logical_state(target_db, expected)
    packaged_bin = tmp_path / "packaged-bin"
    packaged_bin.mkdir()
    # On macOS, psycopg may need pg_config to locate the installed libpq.
    if pg_config := shutil.which("pg_config"):
        (packaged_bin / "pg_config").symlink_to(Path(pg_config).resolve())
    repeat = _drive(target_db, full, packaged_bin=packaged_bin)
    assert repeat.returncode == 0, repeat.stderr
    assert repeat.stdout.splitlines()[-1] == first.stdout.splitlines()[-1]
    assert _counts(target_db) == expected
    assert _logical_state(target_db, expected) == logical_state
    assert target_db.admin("SELECT 'dataset.core_games_base'::regclass::oid;") == oid
    assert _files(full) == baseline

    refuse = _drive(target_db, full, "--without-grid")
    assert refuse.returncode == 1 and "without GRID" in refuse.stderr
    expected_plain = _build(plain, grid=False, players=False, game="synthetic-second")
    result = _drive(target_db, plain, "--without-grid")
    assert result.returncode == 0, result.stderr
    assert _counts(target_db) == expected_plain
    assert target_db.admin("""
        SELECT to_regclass('dataset.v_grid_games_clean') IS NULL,
               to_regclass('dataset.core_game_participants') IS NULL,
               NOT EXISTS (SELECT FROM pg_tables WHERE schemaname = 'grid'),
               NOT EXISTS (SELECT FROM information_schema.columns
                 WHERE table_schema = 'dataset' AND column_name ~ '(^|_)grid(_|$)');
        SELECT id FROM app.saved;
    """) == "t|t|t|t\n8"
    assert target_db.admin("SELECT source FROM dataset.core_team_aliases;") == "leaguepedia"
    assert target_db.admin("SELECT source FROM dataset.core_champion_aliases;") == "leaguepedia"
    assert target_db.admin("SELECT game_id FROM dataset.core_games WHERE winner_side IS NOT NULL;") == "synthetic-second"


def test_runtime_access_survives_grid_reload_cycle(target_db):
    root = target_db.socket.parent
    full, plain = root / "full", root / "plain"
    full_counts = _build(full, reporting=True)
    plain_counts = _build(plain, grid=False, reporting=True)

    def drive(root, *, with_grid):
        with closing(connect_target(target_db.dsn)) as loader:
            counts = reload_dataset(loader, root, require_without_grid=not with_grid)
        assert counts == _counts(target_db) == (full_counts if with_grid else plain_counts)

    def run_go(package, name, *, rejection=None, **settings):
        result = subprocess.run(
            ["go", "test", "-tags", "provision_integration", "-count=1", "-run", f"^{name}$", package],
            cwd=_REPO, capture_output=True, text=True, timeout=45,
            env={**os.environ, "C9_TEST_SOCKET": str(target_db.socket), "C9_TEST_DB": target_db.name,
                 "C9_TEST_HOME": str(target_db.socket.parent), **settings},
        )
        if rejection is None:
            assert result.returncode == 0, result.stdout + result.stderr
        else:
            assert result.returncode == 1 and rejection in result.stdout

    def provision(**settings):
        run_go("./cmd/c9-app-provision", "TestProvisionScratch", **settings)

    drive(full, with_grid=True)
    target_db.admin("""
        CREATE TABLE c9_target.app_runtime (role_oid oid PRIMARY KEY);
        ALTER TABLE c9_target.app_runtime OWNER TO c9_app;
    """)
    provision(rejection="provisioning transaction rejected: SQLSTATE P0001")
    assert target_db.admin("SELECT to_regclass('app.schema_migrations') IS NULL;") == "t"
    target_db.admin("DROP TABLE c9_target.app_runtime;")

    initial = (_REPO / "internal/appstore/migrations/001_initial.sql").read_bytes()
    initial_digest = sha256(initial).hexdigest()
    target_db.admin("BEGIN; SET LOCAL ROLE c9_app;\n" + initial.decode() + f"""
        CREATE TABLE app.schema_migrations (
            version integer PRIMARY KEY CHECK (version > 0),
            digest bytea NOT NULL CHECK (octet_length(digest) = 32)
        );
        INSERT INTO app.schema_migrations VALUES (1, decode('{initial_digest}', 'hex'));
        INSERT INTO app.champion_tiers VALUES ('legacy', 'top', 1, 'A'), ('legacy', 'top', 2, 'C'),
                                              ('legacy', 'top', 3, 'D');
        COMMIT;
    """)
    provision(rejection="provisioning transaction rejected: SQLSTATE 23514")
    assert target_db.admin("""
        SELECT to_regclass('c9_target.app_runtime') IS NULL AND to_regrole('c9_runtime') IS NULL;
        SELECT version, encode(digest, 'hex') FROM app.schema_migrations ORDER BY version;
        SELECT string_agg(tier, ',' ORDER BY champion_id) FROM app.champion_tiers;
        SELECT conname FROM pg_constraint
        WHERE conrelid = 'app.champion_tiers'::regclass AND contype = 'c'
          AND conname LIKE 'champion_tiers_tier%' ORDER BY conname;
    """) == f"t\n1|{initial_digest}\nA,C,D\nchampion_tiers_tier_check"
    target_db.admin("""
        SET ROLE c9_app;
        UPDATE app.champion_tiers SET tier = 'B' WHERE champion_id = 2;
        UPDATE app.champion_tiers SET tier = 'S' WHERE champion_id = 3;
    """)
    provision()

    def migration_state():
        return target_db.admin("""
            SELECT 'app.champion_tiers'::regclass::oid, 'app.schema_migrations'::regclass::oid;
            SELECT version, encode(digest, 'hex') FROM app.schema_migrations ORDER BY version;
        """)

    installed = migration_state()
    credential = root / ".c9-local" / "c9-runtime.dsn"
    assert credential.parent.stat().st_mode & 0o777 == 0o700
    assert credential.stat().st_mode & 0o777 == 0o600
    conn = dbconn.connect(host=str(target_db.socket), hostaddr="", port="55432", dbname=target_db.name,
                          user="c9_runtime", password=conninfo_to_dict(credential.read_text().strip())["password"],
                          sslmode="disable", require_auth="scram-sha-256", connect_timeout=5)
    with conn:
        assert conn.execute("SELECT current_user, inet_server_addr() IS NULL").fetchone() == ("c9_runtime", True)
        conn.execute("""
            INSERT INTO app.series (format, team_a, team_b) VALUES (3, 'practice-a', 'practice-b');
            INSERT INTO app.series_commands VALUES (1, 1, 'start_game', 'practice-a', '', '', 0);
            UPDATE app.series SET revision = 1 WHERE id = 1;
            INSERT INTO app.coach_plans (series_id) VALUES (1);
            INSERT INTO app.coach_plan_choices VALUES (1, 1, 'blue', 'pick', 23);
            INSERT INTO app.champion_tiers VALUES ('practice-a', 'top', 23, 'A');
            INSERT INTO app.champion_tiers VALUES ('practice-a', 'top', 23, 'B')
                ON CONFLICT (team_key, role, champion_id) DO UPDATE SET tier = excluded.tier;
            INSERT INTO app.champion_tiers VALUES ('practice-a', 'mid', 23, 'Practice');
        """)
        conn.commit()

        non_grid = {
            "core_champion_aliases", "core_champions", "core_patches",
            "core_team_aliases", "core_teams", "lp_draft_actions", "lp_matches", "lp_tournaments", "oe_game_teams",
            "oe_games",
        }
        grid_build = {"grid_kill_events", "grid_objective_events", "v_grid_games_clean"}

        def verify_columns(name, expected):
            relation = Identifier("dataset", name)
            columns = dict(conn.execute("""
                SELECT attname, has_column_privilege(attrelid, attnum, 'SELECT')
                FROM pg_attribute
                WHERE attrelid = %s::regclass AND attnum > 0 AND NOT attisdropped
            """, (f"dataset.{name}",)))
            assert {col for col, readable in columns.items() if readable} == expected
            assert conn.execute("SELECT has_table_privilege(%s, 'SELECT')", (f"dataset.{name}",)).fetchone() == (False,)
            for col in sorted(columns):
                query = SQL("SELECT {} FROM {} LIMIT 1").format(Identifier(col), relation)
                if col in expected:
                    assert conn.execute(query).fetchone() is not None
                else:
                    with pytest.raises(psycopg.errors.InsufficientPrivilege), conn.transaction():
                        conn.execute(query)
            with pytest.raises(psycopg.errors.InsufficientPrivilege), conn.transaction():
                conn.execute(SQL("SELECT * FROM {}").format(relation))
            return len(expected), len(columns) - len(expected)

        def verify(stage, *, with_grid):
            with conn.transaction():
                allowed = non_grid | (grid_build if with_grid else set())
                assert {name for (name,) in conn.execute("""
                    SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
                    WHERE n.nspname = 'dataset' AND c.relkind IN ('r','v') AND has_table_privilege(c.oid, 'SELECT')
                """)} == allowed
                for name in sorted(allowed):
                    assert conn.execute(f"SELECT count(*) FROM dataset.{name}").fetchone() is not None
                assert {f"{view}.{column}" for view, column in conn.execute("""
                    SELECT c.relname, a.attname FROM pg_class c JOIN pg_attribute a ON a.attrelid = c.oid
                    WHERE c.oid IN ('dataset.core_games'::regclass, 'dataset.core_game_participants'::regclass)
                      AND a.attnum > 0 AND NOT a.attisdropped AND has_column_privilege(c.oid, a.attnum, 'SELECT')
                """)} == {
                    f"core_games.{column}" for column in (
                        "game_id", "match_id", "overview_page", "year", "is_lck", "datetime_utc", "patch",
                        "n_game_in_match", "oe_game_id", "blue_team_key", "red_team_key", "winner_team_key",
                    )
                } | {
                    f"core_game_participants.{column}" for column in (
                        "game_id", "side", "champion_id", "team_key", "role", "lp_player_handle", "oe_player_handle",
                    )
                }
                oe_allowed, oe_denied = verify_columns("oe_game_players", {
                    "game_id", "side", "champion", "kills", "deaths", "assists",
                })
                assert conn.execute("""
                    SELECT p.team_key, p.role, p.champion_id, sum(o.kills), sum(o.deaths), sum(o.assists)
                    FROM dataset.core_games g
                    JOIN dataset.core_game_participants p ON p.game_id = g.game_id
                    JOIN dataset.oe_games og ON og.game_id = g.oe_game_id AND og.data_complete
                    JOIN dataset.oe_game_players o ON o.game_id = g.oe_game_id AND o.side = p.side
                    JOIN dataset.core_champion_aliases a ON a.source = 'oracles_elixir'
                      AND a.alias = o.champion AND a.champion_id = p.champion_id
                    WHERE p.team_key = 'team-key' AND p.role = 'top'
                    GROUP BY p.team_key, p.role, p.champion_id
                """).fetchall() == [("team-key", "top", 23, 4, 2, 7)]
                assert conn.execute("SELECT has_schema_privilege('grid', 'USAGE')").fetchone() == (False,)
                if with_grid:
                    for query in ("SELECT grid_game_id FROM dataset.core_games",
                                  "SELECT grid_player_id FROM dataset.core_game_participants",
                                  "SELECT * FROM grid.grid_games"):
                        with pytest.raises(psycopg.errors.InsufficientPrivilege), conn.transaction():
                            conn.execute(query)
                    assert conn.execute("SELECT count(*) FROM dataset.v_grid_games_clean").fetchone() == (1,)
                    grid_allowed, grid_denied = verify_columns("grid_structure_events", {
                        "game_id", "team_id", "clock_seconds", "structure_type", "structure_side",
                    })
                    assert conn.execute("""
                        SELECT g.lp_game_id, e.clock_seconds, e.structure_type, e.structure_side, a.team_key,
                               count(*) OVER (PARTITION BY g.lp_game_id, a.team_key, e.structure_type)
                        FROM dataset.v_grid_games_clean g
                        JOIN dataset.grid_structure_events e ON e.game_id = g.game_id
                        JOIN dataset.core_team_aliases a ON a.source = 'grid' AND a.alias_kind = 'id'
                          AND a.alias = e.team_id
                        WHERE a.team_key IN (g.blue_team_key, g.red_team_key)
                        ORDER BY g.lp_game_id, e.clock_seconds, e.structure_type, e.structure_side, a.team_key
                    """).fetchall() == [
                        ("synthetic-first", 480.0, "tower", "red", "team-key", 2),
                        ("synthetic-first", 720.0, "fortifier", "blue", "practice-opponent", 1),
                        ("synthetic-first", 900.0, "tower", "red", "team-key", 2),
                    ]
                    grid_proof = f"GRID {grid_allowed} allowed/{grid_denied} denied + *"
                else:
                    assert conn.execute("SELECT source FROM dataset.core_team_aliases").fetchall() == [("leaguepedia",)]
                    assert conn.execute("""
                        SELECT NOT EXISTS (
                            SELECT FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
                            WHERE (n.nspname = 'dataset'
                                   AND (starts_with(c.relname, 'grid_') OR c.relname = 'v_grid_games_clean'))
                               OR n.nspname = 'grid'
                        ), NOT EXISTS (
                            SELECT FROM pg_attribute
                            WHERE attrelid IN ('dataset.core_games'::regclass, 'dataset.core_game_participants'::regclass)
                              AND attname IN ('grid_game_id', 'grid_player_id') AND NOT attisdropped
                        )
                    """).fetchone() == (True, True)
                    grid_proof = "GRID absent (catalog only; 0 reads)"
                assert conn.execute("""
                    SELECT s.revision, c.kind, p.champion_id, t.tier
                    FROM app.series s JOIN app.series_commands c ON c.series_id = s.id
                    JOIN app.coach_plans a ON a.series_id = s.id JOIN app.coach_plan_choices p ON p.plan_id = a.id
                    JOIN app.champion_tiers t ON t.team_key = s.team_a AND t.champion_id = p.champion_id
                    ORDER BY t.tier COLLATE "C"
                """).fetchall() == [(1, "start_game", 23, "B"), (1, "start_game", 23, "Practice")]
                assert conn.execute("""
                    SELECT tier FROM app.champion_tiers WHERE team_key = 'legacy' ORDER BY champion_id
                """).fetchall() == [("A",), ("B",), ("S",)]
                for tier in ("C", "D", "practice"):
                    with pytest.raises(psycopg.errors.CheckViolation), conn.transaction():
                        conn.execute("UPDATE app.champion_tiers SET tier = %s WHERE team_key = 'legacy'", (tier,))
                for sql in (
                    "SELECT * FROM dataset.lp_games", "SELECT * FROM dataset.core_games_base",
                    "SELECT * FROM dataset.core_games", "SELECT * FROM dataset.core_game_participants",
                    "SELECT * FROM dataset.v_row_counts",
                    "SELECT * FROM c9_etl.objects", "SELECT * FROM c9_etl.migrations",
                    "SELECT * FROM app.schema_migrations", "INSERT INTO app.schema_migrations VALUES (2, ''::bytea)",
                    "INSERT INTO dataset.core_teams DEFAULT VALUES", "DELETE FROM dataset.core_champions",
                    "UPDATE app.series SET team_a = 'not-allowed'", "DELETE FROM app.series_commands",
                    "ALTER TABLE app.series ADD COLUMN not_allowed int", "CREATE TABLE app.not_allowed (id int)",
                    "CREATE SCHEMA not_allowed", "CREATE TEMP TABLE not_allowed (id int)", "SET ROLE c9_app",
                ):
                    with pytest.raises(psycopg.errors.InsufficientPrivilege), conn.transaction():
                        conn.execute(sql)
            run_go("./internal/dbconn", "TestScratchReporting", C9_TEST_WITH_GRID=str(int(with_grid)))
            print(f"{stage}: OE {oe_allowed} allowed/{oe_denied} denied + *; {grid_proof}; denials 42501")

        verify("initial GRID", with_grid=True)
        legacy_grants = """
            GRANT SELECT ON dataset.core_games, dataset.core_game_participants,
                dataset.oe_game_players, dataset.grid_structure_events TO c9_runtime;
            GRANT SELECT (grid_game_id, winner_side) ON dataset.core_games TO c9_runtime;
            GRANT SELECT (grid_player_id, oe_player_id) ON dataset.core_game_participants TO c9_runtime;
            GRANT SELECT (player_id, player_handle) ON dataset.oe_game_players TO c9_runtime;
            GRANT SELECT (event_id, x) ON dataset.grid_structure_events TO c9_runtime;
        """
        target_db.admin(legacy_grants)
        provision()
        assert migration_state() == installed
        verify("reprovisioned GRID", with_grid=True)
        target_db.admin(legacy_grants)
        drive(full, with_grid=True)
        verify("reloaded GRID", with_grid=True)
        drive(plain, with_grid=False)
        verify("no GRID", with_grid=False)
        drive(full, with_grid=True)
        verify("restored GRID", with_grid=True)
        target_db.admin("ALTER FUNCTION c9_target.grant_runtime_dataset_select() RENAME TO paused_grants;")
        with pytest.raises(ReloadError, match="Could not prepare PostgreSQL dataset storage"):
            drive(plain, with_grid=False)
        assert _counts(target_db) == full_counts
        target_db.admin("ALTER FUNCTION c9_target.paused_grants() RENAME TO grant_runtime_dataset_select;")
    assert target_db.admin("""
        SELECT NOT rolcanlogin FROM pg_roles WHERE rolname = 'c9_app';
        SELECT pg_get_userbyid(relowner) FROM pg_class WHERE oid = 'app.schema_migrations'::regclass;
        SELECT array_agg(version ORDER BY version) FROM app.schema_migrations;
    """) == "t\nc9_app\n{1,2,3}"


@pytest.mark.parametrize(("fault", "message"), [
    ("missing", "supported dataset view inventory"),
    ("inventory", "v_row_counts inventory"),
    ("count", "DuckDB rows do not match v_row_counts"),
    ("type", "input columns or types"),
    ("privacy", "forbidden input column"),
    ("handle", "forbidden formatted player handle"),
    ("null-key", "invalid row value or primary key"),
    ("duplicate", "invalid row value or primary key"),
    ("parity", "PostgreSQL content does not match DuckDB"),
    ("external", "Could not read or verify"),
    ("target", "Invalid C9_POSTGRES_DSN"),
])
def test_cli_refuses_bad_input_or_target_and_rolls_back(target_db, tmp_path, fault, message):
    root = tmp_path / "input"
    expected = _build(root, grid=False)
    with connect_target(target_db.dsn) as conn:
        reload_dataset(conn, root)
    _build(root, grid=False, game="synthetic-second")
    if fault in {"missing", "inventory", "count", "external"}:
        with duckdb.connect(str(root / "c9.duckdb")) as source:
            if fault == "missing":
                source.execute("drop view v_row_counts")
            if fault == "inventory":
                source.execute("""
                    create or replace view v_row_counts as
                    select 'synthetic-secret' as table_name, 0::bigint as row_count
                """)
            if fault == "count":
                columns = " union all ".join(
                    f"select '{name}' as table_name, {n + (name == 'core_games')}::bigint as row_count"
                    for name, n in expected.items()
                )
                source.execute("create or replace view v_row_counts as " + columns)
            if fault == "external":
                outside = tmp_path / "synthetic-secret.parquet"
                pq.write_table(pq.read_table(root / "processed/core/core_games.parquet"), outside)
                source.execute(f"create or replace view core_games as select * from read_parquet('{outside}')")
    elif fault == "parity":
        target_db.admin("""
            CREATE FUNCTION app.mutate_copy() RETURNS trigger LANGUAGE plpgsql AS $$
            BEGIN NEW.blue_team_name := 'synthetic-secret'; RETURN NEW; END;
            $$;
            CREATE TRIGGER mutate_copy BEFORE INSERT ON dataset.core_games_base
              FOR EACH ROW EXECUTE FUNCTION app.mutate_copy();
        """)
    elif fault != "target":
        path = root / "processed/core/core_game_participants.parquet"
        data = pq.read_table(path)
        if fault == "type":
            data = data.set_column(data.schema.get_field_index("champion_id"), "champion_id", pa.array(["23"]))
        if fault == "privacy":
            data = data.append_column("real_name", pa.array(["synthetic-secret"]))
        if fault == "handle":
            index = data.schema.get_field_index("lp_player_handle")
            data = data.set_column(index, "lp_player_handle", pa.array(["Handle (synthetic-secret)"]))
        if fault == "null-key":
            data = data.set_column(0, "game_id", pa.array([None], type=pa.string()))
        if fault == "duplicate":
            data = pa.concat_tables([data, data])
        pq.write_table(data, path)
    failure = _drive(target_db, root, wrong_target=fault == "target")
    assert failure.returncode == 1 and not failure.stdout, failure.stderr
    assert message in failure.stderr, failure.stderr
    assert "synthetic-secret" not in failure.stderr and "synthetic-second" not in failure.stderr
    assert _counts(target_db) == expected
    assert target_db.admin("SELECT game_id FROM dataset.core_games WHERE winner_side IS NOT NULL;") == "synthetic-first"


def test_cli_waits_for_purge_before_opening_duckdb(target_db, tmp_path):
    root = tmp_path / "input"
    _build(root)
    with connect_target(target_db.dsn) as purge:
        reload_dataset(purge, root)
        pending = None
        try:
            with purge.transaction():
                lock_reload(purge)
                pending = subprocess.Popen(
                    ["uv", "run", "c9-etl"], cwd=_REPO, env=_environment(target_db, root),
                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                )
                deadline = monotonic() + 15
                while target_db.admin("""
                    SELECT EXISTS (SELECT FROM pg_stat_activity WHERE datname = current_database()
                                   AND wait_event_type = 'Lock' AND wait_event = 'advisory');
                """) != "t":
                    assert pending.poll() is None and monotonic() < deadline, "CLI did not wait for the reload lock"
                    sleep(0.05)
                expected = _build(root, grid=False, game="synthetic-after-purge")
                assert reload_dataset(purge, root, require_without_grid=True) == expected
            stdout, stderr = pending.communicate(timeout=45)
            assert pending.returncode == 0, stderr
            assert stdout.startswith("ETL OK:")
        finally:
            if pending is not None and pending.poll() is None:
                pending.kill()
                pending.communicate(timeout=5)
    assert _counts(target_db) == expected
    assert target_db.admin("SELECT game_id FROM dataset.core_games WHERE winner_side IS NOT NULL;") == (
        "synthetic-after-purge"
    )
    assert target_db.admin("SELECT to_regclass('dataset.v_grid_games_clean') IS NULL;") == "t"