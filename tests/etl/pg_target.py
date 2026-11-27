"""Disposable PostgreSQL clusters with private Unix sockets and no TCP listener."""

from __future__ import annotations

import os
import secrets
import shutil
import signal
import subprocess
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from time import monotonic, sleep
from uuid import uuid4

from psycopg.conninfo import make_conninfo

_BOOTSTRAP = Path(__file__).resolve().parents[2] / "bootstrap"
_PORT = "55432"


def _sql(socket: Path, database: str, script: str) -> str:
    try:
        result = subprocess.run(
            ["psql", "-XqAt", "--no-password", "--set=ON_ERROR_STOP=1", "--username=postgres",
             f"--host={socket}", f"--port={_PORT}", f"--dbname={database}"],
            input=script, capture_output=True, text=True, env={"PATH": os.defpath, "LC_ALL": "C"},
            executable=_psql(), timeout=30, check=True,
        )
    except (OSError, subprocess.SubprocessError):
        raise RuntimeError("Private scratch PostgreSQL admin operation failed.") from None
    return result.stdout.strip()


def _psql() -> str:
    binary = shutil.which("psql")
    if not binary:
        raise RuntimeError("Scratch PostgreSQL requires local psql, initdb and postgres binaries.")
    return binary


@dataclass(frozen=True)
class DisposableDatabase:
    name: str
    dsn: str = field(repr=False)
    socket: Path

    def admin(self, script: str) -> str:
        return _sql(self.socket, self.name, script)

    def bootstrap_storage(self) -> None:
        self.admin((_BOOTSTRAP / "etl-storage.sql").read_text(encoding="utf-8"))


@contextmanager
def provision_test_db(*, legacy: bool = False) -> Iterator[DisposableDatabase]:
    name = f"c9_etl_test_{uuid4().hex}"
    password = secrets.token_hex(32)
    root = Path(tempfile.mkdtemp(prefix="c9-etl-")).resolve()
    try:
        data, socket = root / "data", root / "sock"
        socket.mkdir(mode=0o700)
        if len(os.fsencode(socket / f".s.PGSQL.{_PORT}")) > 103:
            raise RuntimeError("Scratch PostgreSQL needs a shorter TMPDIR for its private socket.")
        local_env = {"PATH": os.environ["PATH"], "HOME": str(root), "TMPDIR": str(root), "LC_ALL": "C"}
        subprocess.run(["initdb", "-D", str(data), "-U", "postgres", "--auth-local=trust", "--auth-host=reject",
                        "--no-instructions", "--no-sync", "--encoding=UTF8"], env=local_env, timeout=30, check=True,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        (data / "pg_hba.conf").write_text(f"""local all postgres trust
local {name} c9_runtime scram-sha-256
local {name} {name} scram-sha-256
""")
        server = subprocess.Popen(["postgres", "-D", str(data), "-h", "", "-k", str(socket), "-p", _PORT,
                                   "-c", "unix_socket_permissions=0700", "-c", "logging_collector=off"],
                                  env=local_env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            deadline = monotonic() + 10
            while (monotonic() < deadline and server.poll() is None
                   and not (socket / f".s.PGSQL.{_PORT}").exists()):
                sleep(0.05)
            if server.poll() is not None or not (socket / f".s.PGSQL.{_PORT}").exists():
                raise RuntimeError("Private scratch PostgreSQL failed to start.")
            for _ in range(100):
                try:
                    if _sql(socket, "postgres", "SELECT inet_server_addr() IS NULL AND current_setting('listen_addresses') = '';") == "t":
                        break
                except RuntimeError:
                    sleep(0.05)
            else:
                raise RuntimeError("Scratch PostgreSQL was not verified as socket-only.")
            _sql(socket, "postgres", f"""
                CREATE ROLE c9_app NOLOGIN;
                CREATE ROLE {name} LOGIN PASSWORD '{password}';
                CREATE DATABASE {name} TEMPLATE template0 ALLOW_CONNECTIONS false;
                \\set target_db {name}
                \\set loader_role {name}
            """ + (_BOOTSTRAP / "target.sql").read_text(encoding="utf-8"))
            dsn = make_conninfo(host=str(socket), port=_PORT, dbname=name, user=name, password=password)
            database = DisposableDatabase(name, dsn, socket)
            if not legacy:
                database.bootstrap_storage()
            yield database
        finally:
            if server.poll() is None:
                server.send_signal(signal.SIGINT)
            try:
                server.wait(timeout=10)
            except subprocess.TimeoutExpired:
                server.send_signal(signal.SIGQUIT)
                server.wait(timeout=5)
                raise RuntimeError("Scratch PostgreSQL needed immediate shutdown.") from None
    finally:
        if 'server' not in locals() or server.poll() is not None:
            shutil.rmtree(root)
            if root.exists():
                raise RuntimeError("Owned scratch PostgreSQL directory was not removed.")
        else:
            raise RuntimeError(f"Could not stop owned scratch PostgreSQL; retained {root}.")
