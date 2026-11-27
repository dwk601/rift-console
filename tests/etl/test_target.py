from __future__ import annotations

from contextlib import closing

import psycopg
import pytest
from pg_target import provision_test_db
from psycopg.conninfo import make_conninfo

from c9data import hosted
from c9data.etl.cli import main as etl
from c9data.etl.target import TargetError, connect_target
from scripts.clean_grid import cli as clean_grid


@pytest.mark.parametrize(
    "dsn",
    [
        None,
        "not a DSN",
        "postgresql://c9_etl:placeholder@db.example.invalid:55432/c9",
        "postgresql://c9_etl:placeholder@localhost:55432/c9",
        "postgresql://c9_etl:placeholder@127.0.0.1:5432/c9",
        "postgresql://c9_etl:placeholder@127.0.0.1/c9",
        "postgresql://c9_etl:placeholder@127.0.0.1:55432/postgres",
        "postgresql://postgres:placeholder@127.0.0.1:55432/c9",
        "postgresql://c9_etl:placeholder@127.0.0.1,db.example.invalid:55432/c9",
        "postgresql://c9_etl:placeholder@127.0.0.1:55432/c9?hostaddr=127.0.0.2",
        "service=elsewhere",
    ],
)
def test_wrong_dsn_never_connects(monkeypatch, dsn):
    monkeypatch.delenv("C9_POSTGRES_DSN", raising=False)
    monkeypatch.setattr(psycopg, "connect", lambda **_: pytest.fail("unsafe DSN reached the driver"))
    with pytest.raises(TargetError, match="C9_POSTGRES_DSN"):
        connect_target(dsn)


def test_verified_loader_can_write_dataset_not_app_or_marker(target_db, monkeypatch):
    target_db.admin("SET ROLE c9_app; CREATE TABLE app.saved (id integer); INSERT INTO app.saved VALUES (1);")
    monkeypatch.setenv("C9_POSTGRES_DSN", target_db.dsn)
    monkeypatch.setenv("PGHOSTADDR", "127.0.0.2")
    monkeypatch.setenv("PGSERVICE", "not-a-configured-service")
    with pytest.raises(TargetError, match="Unset PGSERVICE"):
        connect_target()
    monkeypatch.delenv("PGSERVICE")
    monkeypatch.setenv("PGOPTIONS", "-c search_path=invalid")
    with connect_target() as conn:
        conn.execute("CREATE TABLE dataset.loaded (id integer)")
        conn.execute("INSERT INTO dataset.loaded VALUES (2)")
        for stmt in (
            "DELETE FROM app.saved",
            "CREATE TABLE app.not_allowed (id integer)",
            "TRUNCATE c9_target.marker",
            "DELETE FROM c9_target.etl_namespaces",
            "ALTER SCHEMA grid RENAME TO not_allowed",
            "CREATE SCHEMA not_allowed",
            "CREATE TEMP TABLE not_allowed (id integer)",
        ):
            with pytest.raises(psycopg.errors.InsufficientPrivilege), conn.transaction():
                conn.execute(stmt)
    assert target_db.admin("SELECT id FROM app.saved UNION ALL SELECT id FROM dataset.loaded ORDER BY 1;") == "1\n2"


@pytest.mark.parametrize(
    ("alteration", "message"),
    [
        ("DELETE FROM c9_target.marker;", "protected local database marker"),
        ("GRANT USAGE ON SCHEMA app TO {role};", "isolated from app"),
        ("ALTER ROLE {role} CREATEROLE;", "restricted local loader role"),
        ("DROP SCHEMA grid; CREATE SCHEMA grid; GRANT USAGE, CREATE ON SCHEMA grid TO {role};",
         "namespaces do not match"),
        ("GRANT UPDATE(schema_oid) ON c9_target.etl_namespaces TO {role};", "protected storage marker"),
    ],
)
def test_dsn_cannot_bypass_live_target_checks(target_db, alteration, message):
    target_db.admin(alteration.format(role=target_db.name))
    with pytest.raises(TargetError, match=message):
        connect_target(target_db.dsn)


@pytest.mark.parametrize(("command", "argv"), [(etl, ["--without-grid"]), (clean_grid, ["--yes"])])
@pytest.mark.parametrize(("fault", "reason"), [
    ("unknown profile", "explicitly to hosted or disposable"),
    ("unset root", "exactly match the verified profile roots"),
    ("alternate spelling", "exactly match the verified profile roots"),
    ("wrong starter", "exactly match the verified profile roots"),
    ("wrong hosted root", "must be /srv/rift-console/data"),
    ("wrong address", "match the inspected private database address"),
    ("wrong database session", "does not match the inspected Docker address and identity"),
])
def test_private_commands_refuse_before_using_dataset(command, argv, fault, reason, tmp_path, monkeypatch, capsys):
    data, starter = tmp_path / "data", tmp_path / "starter"
    parquet = data / "processed" / "grid" / "grid_games.parquet"
    parquet.parent.mkdir(parents=True)
    starter.mkdir()
    parquet.write_bytes(b"synthetic GRID file")
    profile = hosted.HOSTED if fault == "wrong hosted root" else hosted.DISPOSABLE
    address = "172.20.0.8"
    docker = hosted.DockerTarget(profile, "a" * 64, "b" * 64, address)
    verified = hosted.VerifiedTarget(docker, data, starter)
    secret = "synthetic-creds-canary"
    dsn = make_conninfo(host=address, hostaddr="172.20.0.9" if fault == "wrong address" else address,
                        port=5432, dbname="c9", user="c9_etl", password=secret)
    monkeypatch.setenv("C9_TARGET_PROFILE", "" if fault == "unknown profile" else profile.name)
    monkeypatch.setenv("C9_POSTGRES_DSN", dsn)
    monkeypatch.delenv("PGSERVICE", raising=False)
    monkeypatch.setenv("C9_DATA_DIR", str(data) + ("/" if fault == "alternate spelling" else ""))
    monkeypatch.setenv("STL_DATA_DIR", str(starter if fault != "wrong starter" else data))
    if fault == "unset root":
        monkeypatch.delenv("C9_DATA_DIR")
    if fault != "unknown profile":
        # Stand in for Docker/host preflight only; verify_loader still checks the session.
        monkeypatch.setattr(hosted, "verify_target", lambda _: verified)
    else:
        monkeypatch.setattr(hosted, "_require_host", lambda: pytest.fail("unknown profile reached the host check"))

    def connect(**params):
        assert fault == "wrong database session", "unsafe target reached the driver"
        assert params["host"] == params["hostaddr"] == address
        assert params["require_auth"] == "scram-sha-256"
        return conn

    def refuse():
        assert command(argv) == 1
        out = capsys.readouterr()
        assert not out.out and reason in out.err and secret not in out.err
        assert parquet.read_bytes() == b"synthetic GRID file"

    if fault == "wrong database session":
        with provision_test_db() as db, closing(connect_target(db.dsn)) as conn:
            # Supply the columns so verification runs to completion, but return a different
            # live backend address, database and role on this restricted socket connection.
            db.admin(f"""
                ALTER TABLE c9_target.marker ADD COLUMN profile text, ADD COLUMN resource text,
                    ADD COLUMN destination text, ADD COLUMN container_name text, ADD COLUMN network_name text,
                    ADD COLUMN volume_name text, ADD COLUMN mount_path text, ADD COLUMN c9_data_dir text,
                    ADD COLUMN stl_data_dir text;
                CREATE FUNCTION c9_target.identity_matches() RETURNS boolean LANGUAGE sql RETURN true;
                GRANT EXECUTE ON FUNCTION c9_target.identity_matches() TO {db.name};
            """)
            monkeypatch.setattr(psycopg, "connect", connect)
            refuse()
            assert conn.closed
    else:
        monkeypatch.setattr(psycopg, "connect", connect)
        refuse()


def test_provisioning_ignores_ambient_dsn_and_cleans_up_after_error(monkeypatch):
    monkeypatch.setenv("C9_POSTGRES_DSN", "deliberately not a DSN")
    with provision_test_db() as first:
        with pytest.raises(ValueError, match="synthetic failure"), provision_test_db() as second:
            assert first.name != second.name
            with connect_target(first.dsn) as conn:
                conn.execute("CREATE TABLE dataset.only_in_first (id integer)")
            with connect_target(second.dsn) as conn:
                assert conn.execute("SELECT to_regclass('dataset.only_in_first')").fetchone() == (None,)
            raise ValueError("synthetic failure")
        assert first.admin(f"SELECT count(*) FROM pg_database WHERE datname = '{second.name}';") == "0"
        assert first.admin(f"SELECT count(*) FROM pg_roles WHERE rolname = '{second.name}';") == "0"
