"""Validate known schemas and apply explicit versioned upgrades."""

from __future__ import annotations

import os
from pathlib import Path
import shlex
import sqlite3
from functools import cache

from .legacy_schema import schema_fingerprint
from .schema_runner import Migration, MigrationError, run_migrations, schema_version
from .schema_v1 import EXPECTED_SCHEMA_FINGERPRINT, apply_schema_v1
from .schema_v2 import apply_schema_v2
from .schema_v3 import apply_schema_v3
from .schema_v4 import apply_schema_v4
from .schema_v5 import apply_schema_v5
from .schema_v6 import apply_schema_v6


MIGRATIONS = (
    Migration(1, "initial schema v1", apply_schema_v1),
    Migration(2, "actual cost bookings", apply_schema_v2),
    Migration(3, "cost booking NK references", apply_schema_v3),
    Migration(4, "direct depreciation targets", apply_schema_v4),
    Migration(5, "mcp api key settings", apply_schema_v5),
    Migration(6, "database activity log", apply_schema_v6),
)


@cache
def _schema_fingerprints() -> dict[int, str]:
    fingerprints = {1: EXPECTED_SCHEMA_FINGERPRINT}
    connection = sqlite3.connect(":memory:")
    try:
        for version in range(1, len(MIGRATIONS) + 1):
            run_migrations(connection, MIGRATIONS[:version])
            fingerprints[version] = schema_fingerprint(connection)
    finally:
        connection.close()
    return fingerprints


def validate_database_schema(connection: sqlite3.Connection) -> int:
    """Validate the complete schema and ledger without modifying the database."""
    version = schema_version(connection)
    if version not in _schema_fingerprints():
        raise MigrationError(f"unsupported schema version {version}")
    run_migrations(connection, MIGRATIONS[:version])
    if schema_fingerprint(connection) != _schema_fingerprints()[version]:
        raise MigrationError(f"unexpected schema v{version} layout")
    return version


def _migration_instruction(path: Path) -> str:
    database = shlex.quote(str(path))
    return (
        f"Database {path} is not schema version 1. "
        f"Run `easyprent-accounting migrate --database {database} --dry-run` "
        f"to validate it, then `easyprent-accounting migrate --database {database} "
        "--cutover` to activate the migrated database."
    )


def _initialize_empty_database(path: Path) -> None:
    connection = sqlite3.connect(path)
    try:
        run_migrations(connection, MIGRATIONS)
    finally:
        # A concurrent starter may have initialized and written to this same
        # file. Never remove it after a failed attempt to initialize it.
        connection.close()


def prepare_database(path: Path) -> None:
    """Upgrade known versioned databases; reject unversioned Legacy data."""

    path = path.expanduser().resolve()
    if not path.exists():
        if not path.parent.is_dir():
            raise RuntimeError(f"Database directory does not exist: {path.parent}")
        try:
            descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            return prepare_database(path)
        os.close(descriptor)
        _initialize_empty_database(path)
        return

    if not path.is_file():
        raise RuntimeError(f"Database path is not a file: {path}")

    try:
        connection = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
        try:
            version = schema_version(connection)
            if version:
                validate_database_schema(connection)
                if version == len(MIGRATIONS):
                    return
        finally:
            connection.close()
    except MigrationError as error:
        raise RuntimeError(_migration_instruction(path)) from error
    except sqlite3.DatabaseError as error:
        raise RuntimeError(f"Database {path} could not be read: {error}") from error

    # Only an empty database or a previously validated version reaches this
    # write path. The runner rechecks the ledger while holding its write lock.
    try:
        _initialize_empty_database(path)
    except MigrationError as error:
        raise RuntimeError(_migration_instruction(path)) from error
