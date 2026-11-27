"""Open PostgreSQL connections without exposing driver diagnostics."""

from __future__ import annotations

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import psycopg


class DatabaseConnectError(RuntimeError):
    """The driver could not connect; no driver message or cause is retained."""


@contextmanager
def quiet_driver() -> Iterator[None]:
    """Silence the psycopg logger tree, whose records carry raw driver messages and connection details."""
    logger = logging.getLogger("psycopg")
    previous = logger.level
    logger.setLevel(logging.CRITICAL + 1)
    try:
        yield
    finally:
        logger.setLevel(previous)


def connect(**params: Any) -> psycopg.Connection:
    """Open a connection with caller-validated parameters; never pass through a driver error."""
    with quiet_driver():
        try:
            return psycopg.connect(**params)
        except (psycopg.Error, OSError, ValueError):
            pass
    raise DatabaseConnectError("Database connection failed.")
