from __future__ import annotations

import psycopg
import pytest
from pg_target import provision_test_db

from c9data.etl.mapping import build_layout, ident, route_row
from c9data.etl.schema import SchemaError, prepare_reload
from c9data.etl.target import TargetError, connect_target


def reload(conn, *, with_grid, game_id):
    layout = build_layout(with_grid=with_grid)
    game = {"game_id": game_id, "winner_side": "blue"}
    alias = {"alias_kind": "name", "team_key": "test-blue"}
    rows = [("core_games", game), ("core_team_aliases", dict(alias, source="leaguepedia", alias="Blue"))]
    if with_grid:
        game.update(grid_game_id="test-grid", grid_picks_agree=True, grid_winner_agree=True)
        rows.extend([
            ("core_team_aliases", dict(alias, source="grid", alias="Blue GRID")),
            ("grid_games", {"game_id": "test-grid", "series_id": "test-series", "finished": True,
                            "series_valid": True, "n_players_with_character": 10}),
        ])
    with conn.transaction(), conn.cursor() as cur:
        prepare_reload(cur, layout)
        for name, row in rows:
            for storage, values in route_row(layout.tables[name], row):
                columns = ", ".join(map(ident, storage.column_names))
                with cur.copy(f"COPY {storage.sql_name} ({columns}) FROM STDIN") as copy:
                    copy.write_row(values)


def test_legacy_target_upgrade_and_repeat_reload():
    with provision_test_db(legacy=True) as db:
        db.admin(f"""
            SET ROLE {db.name};
            CREATE TABLE dataset.saved (id integer);
            INSERT INTO dataset.saved VALUES (7);
            RESET ROLE;
            SET ROLE c9_app;
            CREATE TABLE app.saved (id integer);
            INSERT INTO app.saved VALUES (8);
        """)
        saved_oid = db.admin("SELECT 'dataset.saved'::regclass::oid;")
        with pytest.raises(TargetError, match="protected storage marker"):
            connect_target(db.dsn)
        db.bootstrap_storage()
        with connect_target(db.dsn) as conn:
            reload(conn, with_grid=False, game_id="first")
            base_oid = db.admin("SELECT 'dataset.core_games_base'::regclass::oid;")
            reload(conn, with_grid=False, game_id="second")
        assert db.admin("SELECT version FROM c9_etl.migrations ORDER BY version;") == "1\n2"
        assert db.admin("SELECT 'dataset.saved'::regclass::oid;") == saved_oid
        assert db.admin("SELECT 'dataset.core_games_base'::regclass::oid;") == base_oid
        assert db.admin("SELECT game_id, winner_side FROM dataset.core_games;") == "second|blue"
        assert db.admin("SELECT id FROM dataset.saved UNION ALL SELECT id FROM app.saved ORDER BY 1;") == "7\n8"


def test_bootstrap_does_not_adopt_existing_grid_schema():
    with provision_test_db(legacy=True) as db:
        db.admin("CREATE SCHEMA grid AUTHORIZATION c9_app; CREATE TABLE grid.saved (id integer);")
        with pytest.raises(RuntimeError, match="Private scratch PostgreSQL admin operation failed"):
            db.bootstrap_storage()
        assert db.admin("""
            SELECT to_regnamespace('c9_etl') IS NULL, to_regclass('c9_target.etl_namespaces') IS NULL,
                   to_regclass('grid.saved') IS NOT NULL;
        """) == "t|t|t"


def test_reload_with_grid_without_grid_and_back(target_db):
    with connect_target(target_db.dsn) as conn:
        reload(conn, with_grid=True, game_id="with-grid")
        assert target_db.admin("SELECT lp_game_id FROM dataset.v_grid_games_clean;") == "with-grid"
        assert target_db.admin("SELECT source FROM dataset.core_team_aliases ORDER BY source;") == "grid\nleaguepedia"
        assert target_db.admin("SELECT source FROM dataset.core_team_aliases_base;") == "leaguepedia"

        reload(conn, with_grid=False, game_id="no-grid")
        assert target_db.admin("SELECT tablename FROM pg_tables WHERE schemaname = 'grid';") == ""
        assert target_db.admin("""
            SELECT column_name FROM information_schema.columns
            WHERE table_schema = 'dataset' AND column_name ~ '(^|_)grid(_|$)';
        """) == ""
        assert target_db.admin("SELECT * FROM dataset.v_row_counts WHERE row_count > 0 ORDER BY table_name;") == (
            "core_games|1\ncore_team_aliases|1"
        )
        assert target_db.admin("SELECT source FROM dataset.core_team_aliases;") == "leaguepedia"
        assert target_db.admin("SELECT to_regclass('dataset.v_grid_games_clean') IS NULL;") == "t"
        assert target_db.admin("SELECT game_id FROM dataset.core_games;") == "no-grid"

        reload(conn, with_grid=True, game_id="restored")
        assert target_db.admin("SELECT lp_game_id FROM dataset.v_grid_games_clean;") == "restored"
        assert target_db.admin("SELECT * FROM dataset.v_row_counts WHERE row_count > 0 ORDER BY table_name;") == (
            "core_games|1\ncore_team_aliases|2\ngrid_games|1"
        )


def test_reload_refuses_app_dependencies_atomically(target_db):
    with connect_target(target_db.dsn) as conn:
        reload(conn, with_grid=True, game_id="original")
        target_db.admin("CREATE VIEW app.saved_crosswalk AS SELECT game_id, grid_game_id FROM dataset.core_games;")
        with pytest.raises(psycopg.errors.DependentObjectsStillExist):
            reload(conn, with_grid=False, game_id="unexpected")
        assert target_db.admin("SELECT * FROM app.saved_crosswalk;") == "original|test-grid"
        assert target_db.admin("SELECT lp_game_id FROM dataset.v_grid_games_clean;") == "original"
        target_db.admin("""
            CREATE TABLE app.saved_game (game_id dataset.game_id REFERENCES dataset.core_games_base);
            INSERT INTO app.saved_game VALUES ('original');
        """)
        with pytest.raises(psycopg.errors.FeatureNotSupported, match="foreign key"):
            reload(conn, with_grid=True, game_id="unexpected")
        assert target_db.admin("SELECT game_id FROM app.saved_game;") == "original"
        assert target_db.admin("SELECT lp_game_id FROM dataset.v_grid_games_clean;") == "original"


def test_reload_refuses_to_adopt_existing_relation(target_db):
    target_db.admin("""
        CREATE TABLE dataset.core_games_base (id integer);
        ALTER TABLE dataset.core_games_base OWNER TO c9_app;
        INSERT INTO dataset.core_games_base VALUES (7);
    """)
    with connect_target(target_db.dsn) as conn:
        with pytest.raises(psycopg.errors.DuplicateTable):
            reload(conn, with_grid=False, game_id="unexpected")
    assert target_db.admin("SELECT id FROM dataset.core_games_base;") == "7"
    assert target_db.admin("SELECT to_regclass('c9_etl.migrations') IS NULL;") == "t"


def test_reload_refuses_same_name_replacement(target_db):
    with connect_target(target_db.dsn) as conn:
        reload(conn, with_grid=False, game_id="original")
        conn.execute("ALTER TABLE dataset.core_games_base RENAME TO original_games")
        conn.execute("CREATE TABLE dataset.core_games_base (LIKE dataset.original_games)")
        conn.commit()
        with pytest.raises(SchemaError, match="managed object changed outside the ETL: dataset.core_games_base"):
            reload(conn, with_grid=False, game_id="unexpected")
        assert target_db.admin("SELECT game_id FROM dataset.core_games;") == "original"
