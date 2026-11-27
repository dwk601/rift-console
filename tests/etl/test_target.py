from __future__ import annotations

import psycopg
import pytest
from pg_target import provision_test_db

from c9data.etl.target import TargetError, connect_target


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
