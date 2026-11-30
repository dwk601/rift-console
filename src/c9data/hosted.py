"""Host-namespace targeting for the two private Docker PostgreSQL profiles."""

from __future__ import annotations

import base64
import hashlib
import hmac
import ipaddress
import json
import os
import re
import stat
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path


class HostedTargetError(RuntimeError):
    """A failed target check; never includes subprocess diagnostics or credentials."""


@dataclass(frozen=True)
class Profile:
    name: str
    resource: str
    destination: str
    container: str
    network: str
    volume: str


HOSTED = Profile(
    "hosted", "vvubxg0efvu5ototem5yeamy", "yfuu9mf5lznzperlyolyrnfc",
    "vvubxg0efvu5ototem5yeamy", "rift-console-private", "postgres-data-vvubxg0efvu5ototem5yeamy",
)
DISPOSABLE = Profile(
    "disposable", "c9-v2b-proof-db", "c9-v2b-proof-private",
    "c9-v2b-proof-db", "c9-v2b-proof-private", "c9-v2b-proof-pgdata",
)
PROFILES = {profile.name: profile for profile in (HOSTED, DISPOSABLE)}
PROFILE_ENV = "C9_TARGET_PROFILE"
VERSION = "c9-etl-private-v1"
DATABASE, LOADER, PORT = "c9", "c9_etl", 5432
PGDATA = "/var/lib/postgresql/data"
PROOF_ROOT = Path("/var/tmp/c9-v2b-proof")
PROOF_IMAGE = "postgres:16-alpine"
PROOF_LABEL = "org.rift-console.c9-proof"
_PRIVATE = tuple(map(ipaddress.ip_network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")))
_ID = re.compile(r"[0-9a-f]{64}")
_BOOTSTRAP = Path(__file__).resolve().parents[2] / "bootstrap"


@dataclass(frozen=True)
class DockerTarget:
    profile: Profile
    container_id: str
    network_id: str
    hostaddr: str

    def marker_fields(self) -> tuple[str, ...]:
        p = self.profile
        return (VERSION, p.name, p.resource, p.destination, p.container, p.network, p.volume, PGDATA)


@dataclass(frozen=True)
class VerifiedTarget:
    docker: DockerTarget
    c9_data_dir: Path
    stl_data_dir: Path

    def marker_fields(self) -> tuple[str, ...]:
        return (*self.docker.marker_fields(), str(self.c9_data_dir), str(self.stl_data_dir))


def _require_host() -> None:
    try:
        if (sys.platform == "linux" and os.geteuid() == 0
                and os.path.samefile("/proc/self/ns/net", "/proc/1/ns/net")
                and os.path.samefile("/proc/self/ns/pid", "/proc/1/ns/pid")
                and stat.S_ISSOCK(os.stat("/var/run/docker.sock").st_mode)):
            return
    except OSError:
        pass
    raise HostedTargetError("Use the root operator in the Linux Docker host namespace.")


def _docker(*args: str, input: str | None = None, timeout: int = 30) -> str:
    try:
        result = subprocess.run(
            ["docker", "--host=unix:///var/run/docker.sock", *args], input=input, text=True,
            capture_output=True, env={"PATH": "/usr/bin:/bin", "LC_ALL": "C", "DOCKER_CONFIG": "/dev/null"},
            check=True, timeout=timeout,
        )
        return result.stdout
    except (OSError, ValueError, subprocess.SubprocessError):
        raise HostedTargetError("Docker inspection or private PostgreSQL operation failed.") from None


def _inspect(kind: str, name: str) -> dict:
    try:
        (info,) = json.loads(_docker(kind, "inspect", name))
        if isinstance(info, dict):
            return info
    except (TypeError, ValueError):
        pass
    raise HostedTargetError("Unexpected Docker inspect response.")


def _local_container(pid: int, container_id: str) -> bool:
    if type(pid) is not int or pid <= 1:
        return False
    try:
        cgroups = Path(f"/proc/{pid}/cgroup").read_text(encoding="utf-8")
        return re.search(rf"(?:/|docker-){container_id}(?:\.scope)?(?:/|$)", cgroups, re.MULTILINE) is not None
    except OSError:
        return False


def _docker_identity(profile: Profile, container: dict, network: dict, volume: dict) -> DockerTarget:
    try:
        c_id, n_id = container["Id"], network["Id"]
        config, state, host = container["Config"], container["State"], container["HostConfig"]
        net_settings = container["NetworkSettings"]
        endpoints = net_settings["Networks"]
        endpoint = endpoints[profile.network]
        attached = network["Containers"][c_id]
        (mount,) = container["Mounts"]
        addr = ipaddress.IPv4Address(endpoint["IPAddress"])
        prefix = endpoint["IPPrefixLen"]
        interface = ipaddress.IPv4Interface(f"{addr}/{prefix}")
        if (
            _ID.fullmatch(c_id) and _ID.fullmatch(n_id)
            and container["Name"] == f"/{profile.container}"
            and state["Running"] is True and state["Status"] == "running"
            and not any(state.get(key) for key in ("Paused", "Restarting", "Dead"))
            and _local_container(state["Pid"], c_id)
            and host["Privileged"] is False and not host["PublishAllPorts"] and not host["PortBindings"]
            and host["NetworkMode"] in (profile.network, n_id)
            and all(value is None for value in (net_settings["Ports"] or {}).values())
            and set(endpoints) == {profile.network} and endpoint["NetworkID"] == n_id
            and network["Name"] == profile.network and network["Driver"] == "bridge" and network["Scope"] == "local"
            and (network.get("Options") or {}).get("com.docker.network.bridge.gateway_mode_ipv4", "nat") == "nat"
            and attached["Name"] == profile.container and attached["IPv4Address"] == str(interface)
            and attached["EndpointID"] == endpoint["EndpointID"] and _ID.fullmatch(endpoint["EndpointID"])
            and any(interface.network.subnet_of(block) for block in _PRIVATE)
            and not endpoint.get("GlobalIPv6Address")
            and mount["Type"] == "volume" and mount["Name"] == profile.volume and mount["Destination"] == PGDATA
            and mount["RW"] is True and mount["Driver"] == volume["Driver"] == "local"
            and volume["Scope"] == "local" and not volume["Options"]
            and volume["Name"] == profile.volume and mount["Source"] == volume["Mountpoint"]
            and (profile != DISPOSABLE or (
                config["Image"] == PROOF_IMAGE and network["Internal"] is True
                and all((item.get("Labels") or {}).get(PROOF_LABEL) == "true" for item in (config, network, volume))
            ))
        ):
            return DockerTarget(profile, c_id, n_id, str(addr))
    except (AttributeError, KeyError, TypeError, ValueError):
        pass
    raise HostedTargetError("Docker target is not the exact running private container, bridge and data volume.")


def inspect_target(profile_name: str) -> DockerTarget:
    """Get the address from the local Docker daemon; never accept a caller-supplied address."""
    profile = PROFILES.get(profile_name)
    if profile is None:
        raise HostedTargetError(f"Set {PROFILE_ENV} explicitly to hosted or disposable.")
    _require_host()
    return _docker_identity(profile, _inspect("container", profile.container),
                            _inspect("network", profile.network), _inspect("volume", profile.volume))


def admin_sql(target: DockerTarget, sql: str) -> str:
    """Run stdin SQL as the existing postgres admin over the pinned container's Unix socket."""
    if inspect_target(target.profile.name) != target:
        raise HostedTargetError("Private Docker target changed during verification.")
    return _docker(
        "exec", "-i", "--user=postgres", target.container_id, "env", "-i", "PATH=/usr/local/bin:/usr/bin:/bin",
        "LC_ALL=C", "PGCONNECT_TIMEOUT=5", "PGOPTIONS=-c search_path=pg_catalog,pg_temp",
        "psql", "-XqAt", "--no-password", "--set=ON_ERROR_STOP=1", "--host=/var/run/postgresql",
        f"--port={PORT}", "--username=postgres", f"--dbname={DATABASE}", input=script("hosted-server.sql") + sql,
    ).strip()


def scram_verifier(password: str, salt: bytes) -> str:
    salted = hashlib.pbkdf2_hmac("sha256", password.encode("ascii"), salt, 4096)
    stored = hashlib.sha256(hmac.digest(salted, b"Client Key", "sha256")).digest()
    server = hmac.digest(salted, b"Server Key", "sha256")
    salt64, stored64, server64 = (base64.b64encode(value).decode("ascii") for value in (salt, stored, server))
    return f"SCRAM-SHA-256$4096:{salt64}${stored64}:{server64}"


def script(name: str) -> str:
    return (_BOOTSTRAP / name).read_text(encoding="utf-8")


def checked_roots(profile: Profile, c9: str, stl: str) -> tuple[Path, Path]:
    try:
        roots = tuple(map(Path, (c9, stl)))
        for root, raw in zip(roots, (c9, stl), strict=True):
            if (not root.is_absolute() or root == Path("/") or root.resolve(strict=True) != root
                    or str(root) != raw or not root.is_dir() or any(ord(ch) < 32 for ch in raw)):
                raise ValueError
        if roots[0].is_relative_to(roots[1]) or roots[1].is_relative_to(roots[0]):
            raise ValueError
        if profile == DISPOSABLE:
            if roots != (PROOF_ROOT / "c9-data", PROOF_ROOT / "stl-data"):
                raise ValueError
            for directory in (PROOF_ROOT, *roots):
                info = directory.lstat()
                if info.st_uid != 0 or info.st_mode != stat.S_IFDIR | 0o700:
                    raise ValueError
        return roots[0], roots[1]
    except (OSError, RuntimeError, ValueError):
        raise HostedTargetError("Data roots must be exact canonical, existing, disjoint profile directories.") from None


def verify_target(profile_name: str) -> VerifiedTarget:
    """Read and revalidate Docker, immutable DB identity, role, storage and exact data roots."""
    target = inspect_target(profile_name)
    try:
        fields = json.loads(admin_sql(target, script("hosted-verify.sql")))
        if not isinstance(fields, list) or len(fields) != 10 or tuple(fields[:8]) != target.marker_fields():
            raise ValueError
        c9, stl = checked_roots(target.profile, fields[8], fields[9])
    except (TypeError, ValueError):
        raise HostedTargetError("PostgreSQL identity does not match the exact Docker profile.") from None
    if inspect_target(profile_name) != target:
        raise HostedTargetError("Private Docker target changed during verification.")
    return VerifiedTarget(target, c9, stl)


def verify_loader(conn, target: VerifiedTarget) -> None:
    """Bind the actual loader connection to the preflight target before using it."""
    row = conn.execute("""
        SELECT current_database(), session_user, current_user, host(inet_server_addr()), inet_server_port(),
               current_setting('server_version_num')::int / 10000, c9_target.identity_matches(),
               version, profile, resource, destination, container_name, network_name, volume_name, mount_path,
               c9_data_dir, stl_data_dir
        FROM c9_target.marker
    """).fetchall()
    if row != [(DATABASE, LOADER, LOADER, target.docker.hostaddr, PORT, 16, True, *target.marker_fields())]:
        raise HostedTargetError("Loader connection does not match the inspected Docker address and identity.")
