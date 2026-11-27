"""Provision coach storage and its runtime login from the private Docker host."""

from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
import json
import os
import re
import resource
import secrets
import stat
import sys
from pathlib import Path

import psycopg

from c9data import dbconn, hosted

_ROOT = Path(__file__).resolve().parents[1]
_PASSWORD = re.compile(r"[0-9a-f]{64}")
_SALT = re.compile(r"[A-Za-z0-9+/]{22}==")
_ROLE = "c9_runtime"


def _verifier(target: hosted.DockerTarget, password: str) -> str:
    # Reuse only the public salt on repeat; the full existing verifier stays inside PostgreSQL.
    salt64 = hosted.admin_sql(target, """
        SELECT split_part(split_part(rolpassword, '$', 2), ':', 2)
        FROM pg_authid WHERE rolname = 'c9_runtime' AND rolpassword LIKE 'SCRAM-SHA-256$4096:%';
    """)
    if salt64 and not _SALT.fullmatch(salt64):
        raise hosted.HostedTargetError("Invalid runtime SCRAM salt.")
    salt = base64.b64decode(salt64) if salt64 else secrets.token_bytes(16)
    salted = hashlib.pbkdf2_hmac("sha256", password.encode("ascii"), salt, 4096)
    stored = hashlib.sha256(hmac.digest(salted, b"Client Key", "sha256")).digest()
    server = hmac.digest(salted, b"Server Key", "sha256")
    salt64, stored64, server64 = (base64.b64encode(part).decode("ascii") for part in (salt, stored, server))
    return f"SCRAM-SHA-256$4096:{salt64}${stored64}:{server64}"


def _migration_sql() -> str:
    ledger, pending = [], []
    paths = sorted((_ROOT / "internal/appstore/migrations").iterdir())
    if not paths:
        raise hosted.HostedTargetError("Missing coach-store migrations.")
    for version, path in enumerate(paths, 1):
        if not path.name.startswith(f"{version:03d}_") or path.suffix != ".sql":
            raise hosted.HostedTargetError("Invalid coach-store migration numbering.")
        data = path.read_bytes()
        sql = data.decode("utf-8")
        if "$app_file$" in sql or "$app_apply$" in sql:
            raise hosted.HostedTargetError("Invalid coach-store migration SQL.")
        digest = f"decode('{hashlib.sha256(data).hexdigest()}', 'hex')"
        ledger.append(f"({version}, {digest})")
        pending.append(f"""
    IF installed < {version} THEN
        EXECUTE $app_file${sql}$app_file$;
        INSERT INTO app.schema_migrations (version, digest) VALUES ({version}, {digest});
    END IF;""")
    return f"""
SET LOCAL ROLE c9_app;
SELECT pg_advisory_xact_lock(hashtext('riftconsole.appstore.migrate'), 1) \\gset lock_
CREATE TABLE IF NOT EXISTS app.schema_migrations (
    version integer PRIMARY KEY CHECK (version > 0),
    digest bytea NOT NULL CHECK (octet_length(digest) = 32)
);
DO $app_apply$
DECLARE installed integer := (SELECT count(*) FROM app.schema_migrations);
BEGIN
    IF EXISTS (
        SELECT version, digest FROM app.schema_migrations
        EXCEPT SELECT version, digest FROM (VALUES {', '.join(ledger)}) AS expected(version, digest)
        WHERE version <= installed
    ) THEN
        RAISE EXCEPTION USING ERRCODE = 'P9001', MESSAGE = 'app migration history mismatch';
    END IF;
    {''.join(pending)}
END
$app_apply$;
RESET ROLE;
"""


@dbconn.quiet_driver()
def _verify_login(target: hosted.DockerTarget, password: str) -> None:
    addr = target.hostaddr
    try:
        with dbconn.connect(host=addr, hostaddr=addr, port=hosted.PORT, dbname=hosted.DATABASE, user=_ROLE,
                            password=password, connect_timeout=5, sslmode="disable", gssencmode="disable",
                            require_auth="scram-sha-256", options="-c search_path=pg_catalog", autocommit=True) as conn:
            row = conn.execute("""
                SELECT current_database(), session_user, current_user, host(inet_server_addr()), inet_server_port()
            """).fetchone()
        if row == (hosted.DATABASE, _ROLE, _ROLE, addr, hosted.PORT) and hosted.inspect_target(target.profile.name) == target:
            return
    except (dbconn.DatabaseConnectError, psycopg.Error):
        pass
    raise hosted.HostedTargetError("App SQL committed, but the private runtime SCRAM endpoint did not verify.")


def provision(profile: str, password: str) -> hosted.VerifiedTarget:
    """Accept a host-generated token_hex(32) in memory; never generate, return or rotate a password."""
    if not _PASSWORD.fullmatch(password):
        raise hosted.HostedTargetError("Pass a 64-character lowercase hex runtime password in memory.")
    if any(name.startswith("PG") for name in os.environ):
        raise hosted.HostedTargetError("Unset PG* environment settings before app provisioning.")
    target = hosted.verify_target(profile)
    marker = json.dumps(target.marker_fields()).encode().hex()
    try:
        migrations = _migration_sql()
        init_sql = hosted.script("hosted-app.sql")
        grants = [hosted.script(name) for name in (
            "app-dataset-grants.sql", "app-runtime-grants.sql", "hosted-app-verify.sql",
        )]
    except (OSError, UnicodeError):
        raise hosted.HostedTargetError("Could not read the app provisioning SQL.") from None
    verifier = _verifier(target.docker, password)
    hosted.admin_sql(target.docker, f"\\set target_hex {marker}\n\\set runtime_verifier {verifier}\n"
                     + "\n".join([init_sql, migrations, *grants]))
    _verify_login(target.docker, password)
    return target


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile", choices=hosted.PROFILES)
    args = parser.parse_args()
    try:
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        if not stat.S_ISFIFO(os.fstat(sys.stdin.fileno()).st_mode):
            raise hosted.HostedTargetError("Send the runtime password over an anonymous stdin pipe.")
        data = sys.stdin.buffer.read(66)
        if len(data) != 65 or not data.endswith(b"\n") or not data.isascii():
            raise hosted.HostedTargetError("The stdin pipe must carry exactly one lowercase hex password and LF.")
        provision(args.profile, data[:-1].decode("ascii"))
    except hosted.HostedTargetError as exc:
        print(f"App provisioning refused: {exc}", file=sys.stderr)
        return 1
    except OSError:
        print("App provisioning refused: private host operation failed.", file=sys.stderr)
        return 1
    print("Hosted app provisioning OK: migration ledger and restricted SCRAM runtime verified.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
