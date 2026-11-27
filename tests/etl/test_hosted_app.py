import os
import subprocess
from hashlib import sha256
from pathlib import Path
from secrets import token_hex

import psycopg
import pytest

from c9data import dbconn, hosted
from c9data.etl.mapping import build_layout
from c9data.etl.schema import prepare_reload
from scripts import migrate_hosted_app


def test_hosted_app_provisioning_and_reload(target_db, monkeypatch, capsys):
    # Replace Docker's transport only. The pinned profile, database verification, SQL and SCRAM run for real.
    target_db.admin("ALTER ROLE c9_app RENAME TO local_test_app; CREATE DATABASE c9;")
    hba = Path(target_db.admin("SHOW hba_file;"))
    with hba.open("a") as file:
        file.write("local c9 c9_etl scram-sha-256\nlocal c9 c9_runtime scram-sha-256\n")
    target_db.admin("SELECT pg_reload_conf();")
    socket = str(target_db.socket)
    docker = hosted.DockerTarget(hosted.HOSTED, "a" * 64, "b" * 64, "172.20.0.8")
    roots = [target_db.socket.parent / name for name in ("app-input", "app-other-input")]
    for root in roots:
        root.mkdir()

    def admin_sql(target, sql):
        assert target == docker
        result = subprocess.run(
            ["psql", "-XqAt", "--no-password", "-v", "ON_ERROR_STOP=1", "-U", "postgres", "-d", "c9",
             "-h", socket, "-p", "55432"], input=sql, capture_output=True, text=True, timeout=25,
            env={"PATH": os.environ["PATH"], "LC_ALL": "C", "PGOPTIONS": "-c search_path=pg_catalog,pg_temp"},
        )
        if result.returncode:
            raise hosted.HostedTargetError("Private socket SQL rejected.")
        return result.stdout.strip()

    monkeypatch.setattr(hosted, "inspect_target", lambda profile: docker if profile == "hosted" else None)
    monkeypatch.setattr(hosted, "admin_sql", admin_sql)
    # Exercise mandatory SCRAM on the synthetic socket without touching any network interface.
    def verified_socket_login(target, password):
        with runtime(password) as conn:
            assert conn.execute("SELECT current_database(), session_user, current_user, inet_server_addr()").fetchone() == (
                "c9", "c9_runtime", "c9_runtime", None,
            )

    monkeypatch.setattr(migrate_hosted_app, "_verify_login", verified_socket_login)

    def login(role, **params):
        return dbconn.connect(host=socket, port=55432, dbname="c9", user=role, autocommit=True, **params)

    def runtime(password):
        return login("c9_runtime", password=password, require_auth="scram-sha-256")

    with login("postgres") as admin:
        loader_password, password = token_hex(32), token_hex(32)
        loader_verifier = admin.pgconn.encrypt_password(loader_password.encode(), b"c9_etl", b"scram-sha-256").decode()
        fields = dict(zip(("version", "profile", "resource", "destination", "container_name", "network_name",
                          "volume_name", "mount_path", "c9_data_dir", "stl_data_dir"),
                         (*docker.marker_fields(), *map(str, roots)), strict=True))
        variables = "".join(f"\\set {key} '{value}'\n" for key, value in fields.items())
        assert admin_sql(docker, variables + f"\\set loader_verifier {loader_verifier}\n" + hosted.script("hosted.sql")) == "created"

        admin.execute("CREATE ROLE c9_runtime NOLOGIN")
        with pytest.raises(hosted.HostedTargetError, match="SQL rejected"):
            migrate_hosted_app.provision("hosted", password)
        assert admin.execute("SELECT to_regnamespace('app') IS NULL AND to_regrole('c9_app') IS NULL").fetchone() == (True,)
        admin.execute("DROP ROLE c9_runtime")

        assert migrate_hosted_app.provision("hosted", password).docker == docker
        ledger = admin.execute("SELECT version, digest FROM app.schema_migrations ORDER BY version").fetchall()
        migrations = Path("internal/appstore/migrations")
        expected = [(1, "001_initial.sql"), (2, "002_exact_tiers.sql"), (3, "003_coach_plan_game_revisions.sql")]
        assert ledger == [(version, sha256((migrations / name).read_bytes()).digest()) for version, name in expected]
        assert admin.execute("""
            SELECT rolname, rolcanlogin, NOT (rolsuper OR rolinherit OR rolcreatedb OR rolcreaterole OR rolreplication OR rolbypassrls)
            FROM pg_roles WHERE rolname IN ('c9_app', 'c9_runtime') ORDER BY rolname
        """).fetchall() == [("c9_app", False, True), ("c9_runtime", True, True)]

        with login("c9_etl", password=loader_password, require_auth="scram-sha-256") as loader:
            loader.execute("CREATE TABLE dataset.unregistered (value text)")
            for with_grid in (True, False, True):
                with loader.transaction():
                    prepare_reload(loader.cursor(), build_layout(with_grid=with_grid))
                with runtime(password) as conn:
                    conn.execute("SELECT game_id FROM dataset.core_games")
                    conn.execute("SELECT kills FROM dataset.oe_game_players")
                    if with_grid:
                        conn.execute("SELECT game_id FROM dataset.grid_structure_events")
                        with pytest.raises(psycopg.errors.InsufficientPrivilege):
                            conn.execute("SELECT grid_game_id FROM dataset.core_games")
                    else:
                        assert conn.execute("SELECT to_regclass('dataset.grid_structure_events') IS NULL").fetchone() == (True,)
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                loader.execute("SELECT * FROM app.series")

        admin.execute("ALTER TABLE app.coach_plan_game_revisions ADD COLUMN private_note text")
        with runtime(password) as conn:
            series, = conn.execute("INSERT INTO app.series (format, team_a, team_b) VALUES (3, 'a', 'b') RETURNING id").fetchone()
            plan, = conn.execute("INSERT INTO app.coach_plans (series_id) VALUES (%s) RETURNING id", (series,)).fetchone()
            conn.execute("""
                INSERT INTO app.coach_plan_game_revisions
                       (plan_id, game_number, revision, side, priority_bans, first_pick_target, flex_picks, win_condition, status)
                VALUES (%s, 1, 1, 'blue', '{}', NULL, '{}', '', 'draft')
            """, (plan,))
            assert conn.execute("SELECT status FROM app.coach_plan_game_revisions").fetchone() == ("draft",)
            assert conn.execute("""
                SELECT NOT has_table_privilege('app.coach_plan_game_revisions', 'SELECT,INSERT,UPDATE,DELETE'),
                       NOT has_database_privilege(current_database(), 'CREATE,TEMPORARY'),
                       NOT pg_has_role('c9_app', 'MEMBER') AND NOT pg_has_role('c9_etl', 'MEMBER')
            """).fetchone() == (True, True, True)
            for query in ("SELECT * FROM app.schema_migrations", "SELECT private_note FROM app.coach_plan_game_revisions",
                          "UPDATE app.coach_plan_game_revisions SET side='red'", "UPDATE app.series SET team_a='c'",
                          "CREATE TABLE app.nope ()", "SET ROLE c9_app", "SELECT * FROM grid.grid_games",
                          "TRUNCATE dataset.oe_game_players", "SELECT * FROM dataset.unregistered",
                          "SELECT * FROM c9_etl.objects", "SELECT * FROM c9_target.marker"):
                with pytest.raises(psycopg.errors.InsufficientPrivilege):
                    conn.execute(query)

        migrate_hosted_app.provision("hosted", password)
        assert admin.execute("SELECT version, digest FROM app.schema_migrations ORDER BY version").fetchall() == ledger
        assert admin.execute("SELECT count(*) FROM app.coach_plan_game_revisions").fetchone() == (1,)
        with pytest.raises(hosted.HostedTargetError, match="SQL rejected"):
            migrate_hosted_app.provision("hosted", token_hex(32))
        with runtime(password) as conn:
            assert conn.execute("SELECT count(*) FROM app.series").fetchone() == (1,)

        admin.execute("GRANT SELECT ON app.coach_plan_game_revisions TO c9_runtime")
        with pytest.raises(hosted.HostedTargetError, match="SQL rejected"):
            migrate_hosted_app.provision("hosted", password)
        admin.execute("REVOKE SELECT ON app.coach_plan_game_revisions FROM c9_runtime")
        admin.execute("UPDATE app.schema_migrations SET digest = decode(repeat('01', 32), 'hex') WHERE version = 2")
        with pytest.raises(hosted.HostedTargetError, match="SQL rejected"):
            migrate_hosted_app.provision("hosted", password)
        assert admin.execute("SELECT count(*) FROM app.coach_plan_game_revisions").fetchone() == (1,)
    captured = capsys.readouterr()
    assert not captured.out and not captured.err
