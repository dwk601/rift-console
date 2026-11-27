"""Open only the dedicated local ETL target, with its live boundaries intact."""

from __future__ import annotations

import os
import re
import stat
from pathlib import Path

import psycopg
from psycopg.conninfo import conninfo_to_dict

from c9data import dbconn

_REQUIRED_FIELDS = {"host", "port", "dbname", "user", "password"}
_TEST_NAME = re.compile(r"c9_etl_test_[0-9a-f]{32}")


class TargetError(RuntimeError):
    """Missing, unsafe, or unavailable ETL target (never includes the DSN)."""


def _private_test_socket(host: str) -> bool:
    path = Path(host)
    if (not path.is_absolute() or path.name != 'sock' or not path.parent.name.startswith('c9-etl-')
            or not re.fullmatch(r'[a-zA-Z0-9_./-]+', host)):
        return False
    try:
        root, directory = path.parent.lstat(), path.lstat()
        socket = (path / '.s.PGSQL.55432').lstat()
        return (path.resolve() == path and all(s.st_uid == os.geteuid() for s in (root, directory, socket))
                and root.st_mode == stat.S_IFDIR | 0o700 and directory.st_mode == stat.S_IFDIR | 0o700
                and socket.st_mode == stat.S_IFSOCK | 0o700)
    except OSError:
        return False


def _target_params(dsn: str | None) -> dict[str, str]:
    if not dsn:
        raise TargetError("Set C9_POSTGRES_DSN explicitly for the local ETL database.")
    try:
        if "\0" in dsn:
            raise ValueError
        params = conninfo_to_dict(dsn)
    except (psycopg.Error, UnicodeError, ValueError):
        raise TargetError("Invalid C9_POSTGRES_DSN.") from None
    db = params.get("dbname", "")
    user = params.get("user", "")
    if (
        params.keys() != _REQUIRED_FIELDS
        or params["port"] != "55432"
        or not params["password"]
        or not ((db == "c9" and user == "c9_etl" and params["host"] == "127.0.0.1")
                or (user == db and _TEST_NAME.fullmatch(db) and _private_test_socket(params["host"])))
    ):
        raise TargetError("C9_POSTGRES_DSN must name the dedicated local ETL database and loader role.")
    return params


def verify_storage_namespaces(db: psycopg.Connection | psycopg.Cursor) -> None:
    protected = db.execute("""
        SELECT pg_get_userbyid(n.nspowner) = 'postgres',
               pg_get_userbyid(c.relowner) = 'postgres' AND c.relkind = 'r',
               NOT has_schema_privilege(n.oid, 'CREATE'),
               NOT has_table_privilege(c.oid, 'INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER'),
               NOT has_any_column_privilege(c.oid, 'INSERT,UPDATE,REFERENCES')
        FROM pg_class AS c JOIN pg_namespace AS n ON n.oid = c.relnamespace
        WHERE n.nspname = 'c9_target' AND c.relname = 'etl_namespaces'
        """).fetchone()
    if protected != (True, True, True, True, True):
        raise TargetError("ETL target requires a protected storage marker; check bootstrap/etl-storage.sql.")
    schemas = db.execute("""
        SELECT m.schema_name, n.oid = m.schema_oid AND pg_get_userbyid(n.nspowner) = 'postgres',
               has_schema_privilege(n.oid, 'USAGE') AND has_schema_privilege(n.oid, 'CREATE')
        FROM c9_target.etl_namespaces AS m
        LEFT JOIN pg_namespace AS n ON n.nspname = m.schema_name
        ORDER BY m.schema_name
        """).fetchall()
    if schemas != [(name, True, True) for name in ('c9_etl', 'dataset', 'grid')]:
        raise TargetError("ETL storage namespaces do not match the protected bootstrap marker.")


def _verify(conn: psycopg.Connection, *, db: str, user: str) -> None:
    identity = conn.execute("""
        SELECT current_database(), session_user, current_user,
               r.rolcanlogin AND NOT (r.rolsuper OR r.rolcreatedb OR r.rolcreaterole
                                      OR r.rolreplication OR r.rolbypassrls),
               NOT EXISTS (SELECT FROM pg_auth_members WHERE member = r.oid),
               pg_get_userbyid(d.datdba) = 'postgres',
               NOT has_database_privilege(d.oid, 'CREATE,TEMPORARY')
        FROM pg_roles AS r CROSS JOIN pg_database AS d
        WHERE r.rolname = current_user AND d.datname = current_database()
        """).fetchone()
    if identity != (db, user, user, True, True, True, True):
        raise TargetError("ETL target must use the restricted local loader role.")

    schemas = dict(conn.execute("""
        SELECT nspname::text, pg_get_userbyid(nspowner)::text
        FROM pg_namespace WHERE nspname IN ('app', 'c9_target')
        """))
    if schemas != {"app": "c9_app", "c9_target": "postgres"}:
        raise TargetError("ETL target has unexpected app or marker schema ownership.")
    isolation = conn.execute("""
        SELECT NOT has_schema_privilege('app', 'USAGE,CREATE'),
               NOT has_schema_privilege('public', 'USAGE,CREATE'),
               NOT has_schema_privilege('c9_target', 'CREATE')
        """).fetchone()
    if isolation != (True, True, True):
        raise TargetError("ETL loader must be isolated from app and admin schemas.")

    marker = conn.execute("""
        SELECT m.version, pg_get_userbyid(c.relowner) = 'postgres', c.relkind = 'r',
               NOT has_table_privilege(c.oid, 'INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER'),
               NOT has_any_column_privilege(c.oid, 'INSERT,UPDATE,REFERENCES')
        FROM c9_target.marker AS m
        JOIN pg_class AS c ON c.oid = 'c9_target.marker'::regclass
        LIMIT 2
        """).fetchall()
    if marker != [("c9-etl-local-v1", True, True, True, True)]:
        raise TargetError("ETL target is missing the protected local database marker.")
    verify_storage_namespaces(conn)


@dbconn.quiet_driver()
def connect_target(dsn: str | None = None) -> psycopg.Connection:
    """Return an idle, verified connection. Without an override, read only the process env."""
    if "PGSERVICE" in os.environ:
        raise TargetError("Unset PGSERVICE before using C9_POSTGRES_DSN.")
    params = _target_params(dsn if dsn is not None else os.environ.get("C9_POSTGRES_DSN"))
    try:
        # PGHOSTADDR and PGOPTIONS would otherwise apply even to a fully specified DSN.
        conn = dbconn.connect(
            **params,
            hostaddr="127.0.0.1" if params["dbname"] == "c9" else "",
            options="-c search_path=pg_catalog,dataset",
            client_encoding="UTF8",
            connect_timeout=5,
            sslmode="disable",
            gssencmode="disable",
            channel_binding="disable",
            require_auth="scram-sha-256",
        )
    except dbconn.DatabaseConnectError:
        raise TargetError("Could not connect to the dedicated local ETL database.") from None
    try:
        with conn.transaction():
            if params["dbname"] != "c9" and conn.execute(
                "SELECT inet_server_addr() IS NULL"
            ).fetchone() != (True,):
                raise TargetError("ETL tests require a private socket-only PostgreSQL instance.")
            _verify(conn, db=params["dbname"], user=params["user"])
    except psycopg.Error:
        conn.close()
        raise TargetError("Could not verify the dedicated local ETL database marker and role.") from None
    except BaseException:
        conn.close()
        raise
    return conn
