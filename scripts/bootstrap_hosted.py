"""Bootstrap or verify one private PostgreSQL profile from its Docker host."""

from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
import os
import re
import secrets
import sys
from pathlib import Path

import psycopg
from psycopg.conninfo import make_conninfo

from c9data import dbconn, hosted

_SECRET_FILE = f"{hosted.PGDATA}/c9-private-etl.password"
_PASSWORD = re.compile(r"[0-9a-f]{64}")
_FIELDS = ("version", "profile", "resource", "destination", "container_name", "network_name",
           "volume_name", "mount_path", "c9_data_dir", "stl_data_dir")


def _scram(password: str) -> str:
    salt = secrets.token_bytes(16)
    salted = hashlib.pbkdf2_hmac("sha256", password.encode("ascii"), salt, 4096)
    stored = hashlib.sha256(hmac.digest(salted, b"Client Key", "sha256")).digest()
    server = hmac.digest(salted, b"Server Key", "sha256")
    salt64, stored64, server64 = (base64.b64encode(value).decode("ascii") for value in (salt, stored, server))
    return f"SCRAM-SHA-256$4096:{salt64}${stored64}:{server64}"


def _write_password(target: hosted.DockerTarget, password: str) -> None:
    if hosted.inspect_target(target.profile.name) != target:
        raise hosted.HostedTargetError("Private Docker target changed before credential installation.")
    hosted._docker("exec", "-i", "--user=postgres", target.container_id, "/bin/sh", "-ceu",
                   'umask 077; set -C; test ! -e "$1"; test ! -L "$1"; IFS= read -r secret; '
                   'printf "%s\\n" "$secret" > "$1"', "sh", _SECRET_FILE, input=f"{password}\n")


def _read_password(target: hosted.DockerTarget) -> str:
    if hosted.inspect_target(target.profile.name) != target:
        raise hosted.HostedTargetError("Private Docker target changed before credential readback.")
    data = hosted._docker(
        "exec", "--user=postgres", target.container_id, "/bin/sh", "-ceu",
        'test ! -L "$1"; test -f "$1"; test -O "$1"; test "$(stat -c %a:%h:%s "$1")" = 600:1:65; '
        'exec cat "$1"', "sh", _SECRET_FILE,
    )
    if not data.endswith("\n") or not _PASSWORD.fullmatch(data[:-1]):
        raise hosted.HostedTargetError("Invalid private loader credential file.")
    return data[:-1]


def _bootstrap(target: hosted.VerifiedTarget) -> None:
    password = secrets.token_hex(32)
    values = dict(zip(_FIELDS, target.marker_fields(), strict=True))
    variables = "".join(
        f"\\set {name}_b64 {base64.b64encode(value.encode()).decode('ascii')}\n" for name, value in values.items()
    )
    decoded = ", ".join(f"convert_from(decode(:'{name}_b64', 'base64'), 'UTF8') AS {name}" for name in values)
    sql = (f"\\set loader_verifier {_scram(password)}\n{variables}SELECT {decoded} \\gset\n"
           + hosted.script("hosted.sql"))
    state = hosted.admin_sql(target.docker, sql)
    if state == "created":
        _write_password(target.docker, password)
    elif state != "existing":
        raise hosted.HostedTargetError("Unexpected private bootstrap result.")


def _verified_dsn(target: hosted.VerifiedTarget) -> str:
    addr = target.docker.hostaddr
    params = dict(host=addr, hostaddr=addr, port=hosted.PORT, dbname=hosted.DATABASE, user=hosted.LOADER,
                  password=_read_password(target.docker))
    try:
        with dbconn.connect(**params, connect_timeout=5, sslmode="disable", gssencmode="disable",
                            channel_binding="disable", require_auth="scram-sha-256",
                            options="-c search_path=pg_catalog", client_encoding="UTF8") as conn:
            hosted.verify_loader(conn, target)
    except (dbconn.DatabaseConnectError, psycopg.Error):
        raise hosted.HostedTargetError("Could not verify private loader credentials and SCRAM TCP connection.") from None
    return make_conninfo(**params)


def _create_disposable() -> None:
    hosted._require_host()
    p = hosted.DISPOSABLE
    hosted._docker("image", "inspect", hosted.PROOF_IMAGE)
    for kind, name in (("container", p.container), ("volume", p.volume), ("network", p.network)):
        flags = ("--all",) if kind == "container" else ()
        if hosted._docker(kind, "ls", *flags, "--quiet", "--filter", f"name={name}").strip():
            raise hosted.HostedTargetError("Disposable Docker names must be unused; no object was adopted.")
    root = hosted.PROOF_ROOT
    root.mkdir(mode=0o700)
    for name in ("c9-data", "stl-data"):
        (root / name).mkdir(mode=0o700)
    instance = secrets.token_hex(16)
    stamp = f"{hosted.PROOF_LABEL}.instance"
    labels = ("--label", f"{hosted.PROOF_LABEL}=true", "--label", f"{stamp}={instance}")
    net_id = hosted._docker("network", "create", "--internal", "--driver=bridge", *labels, p.network).strip()
    hosted._docker("volume", "create", "--driver=local", *labels, p.volume)
    if (hosted._inspect("network", p.network)["Id"] != net_id
            or (hosted._inspect("volume", p.volume).get("Labels") or {}).get(stamp) != instance):
        raise hosted.HostedTargetError("Disposable Docker names changed during creation; no object was adopted.")
    hosted._docker(
        "run", "-d", "--pull=never", "--name", p.container, "--network", net_id, *labels,
        "--mount", f"type=volume,source={p.volume},target={hosted.PGDATA}",
        "--env", "POSTGRES_DB=c9", "--env", "POSTGRES_INITDB_ARGS=--auth-local=peer --auth-host=scram-sha-256",
        "--env", "POSTGRES_HOST_AUTH_METHOD=scram-sha-256", "--entrypoint=/bin/sh", hosted.PROOF_IMAGE, "-ceu",
        'export POSTGRES_PASSWORD="$(od -An -v -N32 -tx1 /dev/urandom | tr -d " \\n")"; '
        'exec /usr/local/bin/docker-entrypoint.sh postgres',
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("create-disposable", help="create fixed-name proof resources, never pull or adopt")
    for action in ("bootstrap", "verify", "exec"):
        command = commands.add_parser(action)
        command.add_argument("profile", choices=hosted.PROFILES)
        if action == "bootstrap":
            command.add_argument("--c9-data-dir", required=True)
            command.add_argument("--stl-data-dir", required=True)
        if action == "exec":
            command.add_argument("argv", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    try:
        if args.action == "create-disposable":
            _create_disposable()
            print("Disposable PostgreSQL started; bootstrap after PostgreSQL is ready.")
            return 0
        for name in tuple(os.environ):
            if name.startswith("PG"):
                del os.environ[name]
        if args.action == "bootstrap":
            docker = hosted.inspect_target(args.profile)
            roots = hosted.checked_roots(docker.profile, args.c9_data_dir, args.stl_data_dir)
            requested = hosted.VerifiedTarget(docker, *roots)
            _bootstrap(requested)
        target = hosted.verify_target(args.profile)
        if args.action == "bootstrap" and requested != target:
            raise hosted.HostedTargetError("Existing bootstrap identity does not match the requested data roots.")
        dsn = _verified_dsn(target)
        if args.action == "exec":
            argv = args.argv[1:] if args.argv[:1] == ["--"] else args.argv
            if not argv:
                raise hosted.HostedTargetError("Pass the operator command after the explicit profile.")
            os.execvpe(argv[0], argv, {**os.environ, hosted.PROFILE_ENV: args.profile, "C9_POSTGRES_DSN": dsn,
                                      "C9_DATA_DIR": str(target.c9_data_dir), "STL_DATA_DIR": str(target.stl_data_dir)})
        print(f"Private PostgreSQL profile verified: {args.profile}.")
        return 0
    except (hosted.HostedTargetError, OSError) as exc:
        detail = str(exc) if isinstance(exc, hosted.HostedTargetError) else "Private host operation failed."
        print(f"Bootstrap refused: {detail}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
