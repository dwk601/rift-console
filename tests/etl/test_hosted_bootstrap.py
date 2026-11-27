import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import psycopg
import pytest

from c9data import hosted
from scripts import bootstrap_hosted


@pytest.mark.parametrize("drift", [None, "name", "ports", "network", "network-id", "mount", "volume", "address", "pid"])
def test_host_preflight_uses_only_the_exact_docker_endpoint(monkeypatch, drift):
    container_id, network_id, endpoint_id = (ch * 64 for ch in "abc")
    mountpoint = "/var/lib/docker/volumes/postgres-data-vvubxg0efvu5ototem5yeamy/_data"
    endpoint = {"NetworkID": network_id, "EndpointID": endpoint_id, "IPAddress": "172.20.0.8", "IPPrefixLen": 16}
    container = {
        "Id": container_id, "Name": "/vvubxg0efvu5ototem5yeamy", "Config": {},
        "State": {"Running": True, "Status": "running", "Pid": 487},
        "HostConfig": {"Privileged": False, "PublishAllPorts": False, "PortBindings": {},
                       "NetworkMode": "rift-console-private"},
        "NetworkSettings": {"Ports": {"5432/tcp": None}, "Networks": {"rift-console-private": endpoint}},
        "Mounts": [{"Type": "volume", "Name": "postgres-data-vvubxg0efvu5ototem5yeamy", "Driver": "local",
                    "Destination": "/var/lib/postgresql/data", "Source": mountpoint, "RW": True}],
    }
    network = {
        "Id": network_id, "Name": "rift-console-private", "Scope": "local", "Driver": "bridge",
        "Containers": {container_id: {"Name": "vvubxg0efvu5ototem5yeamy", "EndpointID": endpoint_id,
                                      "IPv4Address": "172.20.0.8/16"}},
    }
    volume = {"Name": "postgres-data-vvubxg0efvu5ototem5yeamy", "Driver": "local", "Scope": "local",
              "Mountpoint": mountpoint, "Options": None}
    if drift == "name":
        container["Name"] = "/another-db"
    elif drift == "ports":
        container["NetworkSettings"]["Ports"]["5432/tcp"] = [{"HostIp": "127.0.0.1", "HostPort": "5432"}]
    elif drift == "network":
        container["NetworkSettings"]["Networks"]["bridge"] = {}
    elif drift == "network-id":
        endpoint["NetworkID"] = "d" * 64
    elif drift == "mount":
        container["Mounts"].append({"Type": "bind", "Destination": "/docker-entrypoint-initdb.d"})
    elif drift == "volume":
        volume["Options"] = {"device": "/arbitrary"}
    elif drift == "address":
        endpoint["IPAddress"] = "8.8.8.8"
        network["Containers"][container_id]["IPv4Address"] = "8.8.8.8/16"
    elif drift == "pid":
        container["State"]["Pid"] = 1
    responses = {
        ("container", "inspect", "vvubxg0efvu5ototem5yeamy"): container,
        ("network", "inspect", "rift-console-private"): network,
        ("volume", "inspect", "postgres-data-vvubxg0efvu5ototem5yeamy"): volume,
    }

    def inspect(argv, **kwargs):
        assert argv[:2] == ["docker", "--host=unix:///var/run/docker.sock"]
        assert "DOCKER_HOST" not in kwargs["env"]
        return subprocess.CompletedProcess(argv, 0, json.dumps([responses[tuple(argv[2:])]]), "")

    monkeypatch.setenv("DOCKER_HOST", "tcp://wrong-host:2375")
    def read_cgroup(path, *, encoding):
        assert path == Path("/proc/487/cgroup")
        return f"0::/system.slice/docker-{container_id}.scope\n"

    monkeypatch.setattr(hosted, "_require_host", lambda: None)  # No Docker daemon or host access in tests.
    monkeypatch.setattr(Path, "read_text", read_cgroup)
    monkeypatch.setattr(subprocess, "run", inspect)
    if drift is None:
        target = hosted.inspect_target("hosted")
        assert (target.hostaddr, target.container_id, target.network_id) == ("172.20.0.8", container_id, network_id)
    else:
        with pytest.raises(hosted.HostedTargetError, match="exact running private container"):
            hosted.inspect_target("hosted")


class _Secret(str):
    def __repr__(self) -> str:
        return "<redacted>"


_CATALOG_STATE = """
    SELECT (SELECT array_agg(rolname ORDER BY rolname) FROM pg_roles),
           (SELECT array_agg(nspname ORDER BY nspname) FROM pg_namespace),
           (SELECT datacl::text FROM pg_database WHERE datname = 'c9'),
           (SELECT nspacl::text FROM pg_namespace WHERE nspname = 'public')
"""


def _psql(socket: Path, script: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["psql", "-XqAt", "--no-password", "--set=ON_ERROR_STOP=1", "--username=postgres", f"--host={socket}",
         "--port=55432", "--dbname=c9"],
        input=script, text=True, capture_output=True, timeout=30,
        env={"PATH": os.environ["PATH"], "LC_ALL": "C", "PGCONNECT_TIMEOUT": "5",
             "PGOPTIONS": "-c search_path=pg_catalog,pg_temp"},
    )


def _first_error(stderr: str) -> str:
    return next((line.partition("ERROR:")[2].strip() for line in stderr.splitlines() if "ERROR:" in line), "")


def _connect(socket: Path, **params) -> psycopg.Connection:
    return psycopg.connect(host=str(socket), port=55432, dbname="c9", autocommit=True, **params)


@pytest.fixture
def socket_wrapper(target_db, monkeypatch) -> SimpleNamespace:
    """Run the public bootstrap and verify commands; replace only Docker, its credential file and loader TCP."""
    target_db.admin("ALTER ROLE c9_app RENAME TO existing_test_app; CREATE DATABASE c9;")
    hba = Path(target_db.admin("SHOW hba_file;"))
    with hba.open("a") as file:
        file.write("local c9 c9_etl scram-sha-256\n")
    target_db.admin("SELECT pg_reload_conf();")
    roots = tuple(target_db.socket.parent / name for name in ("c9-input", "stl-input"))
    for root in roots:
        root.mkdir()
    docker = hosted.DockerTarget(hosted.HOSTED, "a" * 64, "b" * 64, "172.20.0.8")
    errors: list[str] = []
    passwords: list[_Secret] = []

    def admin_sql(target, sql):
        assert target == docker
        result = _psql(target_db.socket, sql)
        if result.returncode:
            errors.append(_first_error(result.stderr))
            raise hosted.HostedTargetError("Private socket SQL rejected.")
        return result.stdout.strip()

    def install_password(target, password):
        passwords.append(_Secret(password))

    def no_docker(*args, **kwargs):
        raise AssertionError("The private socket proof must not reach Docker.")

    def loader_dsn(target):
        return ""

    def command(*argv: str) -> int:
        monkeypatch.setattr(sys, "argv", ["bootstrap_hosted.py", *argv])
        return bootstrap_hosted.main()

    def bootstrap() -> int:
        return command("bootstrap", "hosted", "--c9-data-dir", str(roots[0]), "--stl-data-dir", str(roots[1]))

    def verify() -> int:
        return command("verify", "hosted")

    for name in [name for name in os.environ if name.startswith("PG")]:
        monkeypatch.delenv(name)
    monkeypatch.setattr(hosted, "_docker", no_docker)
    monkeypatch.setattr(hosted, "inspect_target", lambda profile: docker)
    monkeypatch.setattr(hosted, "admin_sql", admin_sql)
    monkeypatch.setattr(bootstrap_hosted, "_write_password", install_password)
    monkeypatch.setattr(bootstrap_hosted, "_verified_dsn", loader_dsn)
    return SimpleNamespace(bootstrap=bootstrap, verify=verify, errors=errors, passwords=passwords, admin_sql=admin_sql)


def test_sql_creates_protected_identity_and_reverifies_without_adopting(target_db, socket_wrapper):
    hba_path = Path(target_db.admin("SHOW hba_file;"))
    hba_contents = hba_path.read_bytes()
    with _connect(target_db.socket, user="postgres") as admin:
        admin.execute("CREATE ROLE c9_etl NOLOGIN")
        admin.execute("ALTER ROLE postgres PASSWORD 'synthetic admin sentinel'")
        admin_password = admin.execute("SELECT rolpassword FROM pg_authid WHERE rolname = 'postgres'").fetchone()
        assert socket_wrapper.bootstrap() == 1
        assert socket_wrapper.errors == ["bootstrap will not adopt existing roles or database objects"]
        assert admin.execute("SELECT to_regnamespace('c9_target') IS NULL").fetchone() == (True,)
        assert admin.execute("SELECT rolcanlogin FROM pg_roles WHERE rolname = 'c9_etl'").fetchone() == (False,)
        admin.execute("DROP ROLE c9_etl")

        assert socket_wrapper.bootstrap() == 0
        assert len(socket_wrapper.passwords) == 1
        assert socket_wrapper.verify() == 0
        with _connect(target_db.socket, user="c9_etl", password=socket_wrapper.passwords[0],
                      require_auth="scram-sha-256") as loader:
            assert loader.execute("SELECT c9_target.identity_matches()").fetchone() == (True,)
            loader.execute("CREATE TABLE dataset.loader_owned (value integer)")
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                loader.execute("UPDATE c9_target.marker SET resource = 'replacement'")
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                loader.execute("DROP SCHEMA grid")

        assert socket_wrapper.bootstrap() == 0
        assert len(socket_wrapper.passwords) == 1
        assert socket_wrapper.verify() == 0
        assert admin.execute("SELECT rolpassword FROM pg_authid WHERE rolname = 'postgres'").fetchone() == admin_password
        assert hba_path.read_bytes() == hba_contents
        admin.execute("DROP SCHEMA grid; CREATE SCHEMA grid; GRANT USAGE, CREATE ON SCHEMA grid TO c9_etl")
        assert socket_wrapper.bootstrap() == 1
        assert len(socket_wrapper.passwords) == 1
        assert socket_wrapper.verify() == 1


def test_late_failure_rolls_back_the_wrapper_bootstrap(target_db, socket_wrapper, monkeypatch):
    def fail_before_commit(docker, sql):
        injected = sql.replace("COMMIT;\nSELECT 'created';", "SELECT 1 / 0;\nCOMMIT;\nSELECT 'created';")
        return socket_wrapper.admin_sql(docker, injected)

    with _connect(target_db.socket, user="postgres") as admin:
        before = admin.execute(_CATALOG_STATE).fetchone()
        monkeypatch.setattr(hosted, "admin_sql", fail_before_commit)
        assert socket_wrapper.bootstrap() == 1
        assert socket_wrapper.errors == ["division by zero"]
        assert socket_wrapper.passwords == []
        assert admin.execute(_CATALOG_STATE).fetchone() == before

        monkeypatch.setattr(hosted, "admin_sql", socket_wrapper.admin_sql)
        assert socket_wrapper.bootstrap() == 0
        assert len(socket_wrapper.passwords) == 1
        assert socket_wrapper.verify() == 0
