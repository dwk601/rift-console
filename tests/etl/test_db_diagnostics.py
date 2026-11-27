import logging
from contextlib import nullcontext
from types import SimpleNamespace

import psycopg
import pytest

from c9data import paths
from c9data.etl import cli, target
from c9data.etl.schema import ExternalDependencyError, SchemaError
from scripts import clean_grid

_CANARY = "synthetic-db-output-canary"
_CLEAN_GRID_FAILURES = {
    "paths": ("_verify_paths", paths.PathsError),
    "dependency": ("purge_grid", ExternalDependencyError),
    "dependent": ("purge_grid", psycopg.errors.DependentObjectsStillExist),
    "storage": ("purge_grid", SchemaError),
}


def _driver_error(logger, error):
    logging.getLogger(logger).warning("driver diagnostic: %s", _CANARY)
    raise error(_CANARY)


def _raise(error):
    raise error(_CANARY)


def _refuse_dial(**_):
    pytest.fail("unexpected attempt to open a real database connection")


def _arrange_driver(monkeypatch, stage):
    if stage == "connect":
        monkeypatch.setattr(psycopg, "connect", lambda **_: _driver_error("psycopg.waiting", psycopg.OperationalError))
    elif stage == "verify":
        unverified = SimpleNamespace(
            transaction=lambda: _driver_error("psycopg.transaction", psycopg.OperationalError), close=lambda: None,
        )
        monkeypatch.setattr(psycopg, "connect", lambda **_: unverified)


def _arrange_etl(monkeypatch, stage):
    if stage == "close":
        closing = SimpleNamespace(close=lambda: _driver_error("psycopg", psycopg.OperationalError))
        monkeypatch.setattr(target, "connect_target", lambda: closing)
        monkeypatch.setattr(cli, "reload_dataset", lambda *_args, **_kwargs: {})
    else:
        _arrange_driver(monkeypatch, stage)


def _arrange_clean_grid(monkeypatch, stage):
    if stage in ("connect", "verify"):
        _arrange_driver(monkeypatch, stage)
        return
    attr, error = _CLEAN_GRID_FAILURES[stage]
    monkeypatch.setattr(target, "connect_target", lambda: SimpleNamespace(
        transaction=nullcontext, cursor=nullcontext, close=lambda: None,
    ))
    monkeypatch.setattr(clean_grid, "lock_reload", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(clean_grid, "_verify_paths", lambda _: None)
    monkeypatch.setattr(clean_grid, "purge_grid", lambda _: None)
    monkeypatch.setattr(clean_grid, attr, lambda *_args: _raise(error))


@pytest.mark.parametrize(("command", "stage", "message"), [
    ("etl", "connect", "FAIL ETL: Could not connect to the dedicated local ETL database."),
    ("etl", "verify", "FAIL ETL: Could not verify the dedicated local ETL database marker and role."),
    ("etl", "close", "FAIL ETL: PostgreSQL operation failed."),
    ("clean-grid", "connect", "FAIL clean-grid: Could not connect to the dedicated local ETL database."),
    ("clean-grid", "verify", "FAIL clean-grid: Could not verify the dedicated local ETL database marker and role."),
    ("clean-grid", "paths", "FAIL clean-grid: Unsafe local dataset path; could not verify dataset roots or files."),
    ("clean-grid", "dependency", "FAIL clean-grid: Remove external dependencies on ETL storage before purging GRID."),
    ("clean-grid", "dependent", "FAIL clean-grid: Remove external dependencies on ETL storage before purging GRID."),
    ("clean-grid", "storage", "FAIL clean-grid: PostgreSQL storage operation failed."),
])
def test_db_commands_emit_only_fixed_diagnostics(command, stage, message, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("C9_DATA_DIR", str(tmp_path / "input"))
    monkeypatch.setenv("STL_DATA_DIR", str(tmp_path / "starter"))
    monkeypatch.setenv("C9_POSTGRES_DSN", f"host=127.0.0.1 port=55432 dbname=c9 user=c9_etl password={_CANARY}")
    monkeypatch.delenv("PGSERVICE", raising=False)
    monkeypatch.delenv("C9_TARGET_PROFILE", raising=False)
    monkeypatch.setattr(psycopg, "connect", _refuse_dial)
    if command == "etl":
        _arrange_etl(monkeypatch, stage)
    else:
        _arrange_clean_grid(monkeypatch, stage)

    root = logging.getLogger()
    handler = logging.StreamHandler()
    root.addHandler(handler)
    try:
        result = cli.main([]) if command == "etl" else clean_grid.cli(["--yes"])
    finally:
        root.removeHandler(handler)

    stdout, stderr = capsys.readouterr()
    if _CANARY in stdout or _CANARY in stderr:
        pytest.fail("synthetic connection detail appeared in process output", pytrace=False)
    assert (result, stdout, stderr) == (1, "", message + "\n")


def test_clean_grid_does_not_echo_invalid_arguments(capsys):
    with pytest.raises(SystemExit) as rejected:
        clean_grid.cli(["--unexpected", _CANARY])
    assert rejected.value.code == 2
    assert capsys.readouterr() == ("", "clean-grid: invalid arguments or missing --yes; see --help.\n")
