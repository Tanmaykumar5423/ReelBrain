"""SQLite connection setup and optional sqlite-vec loading."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from .migrate import migrate

DEFAULT_TIMEOUT_SECONDS = 5.0


class DatabaseIntegrityError(RuntimeError):
    """A database failed SQLite's startup integrity check."""


def _load_sqlite_vec(connection: sqlite3.Connection) -> bool:
    """Load sqlite-vec through its Python package or SQLite extension."""
    try:
        connection.enable_load_extension(True)
        try:
            import sqlite_vec
        except ImportError:
            sqlite_vec = None
        if sqlite_vec is not None:
            try:
                sqlite_vec.load(connection)
                return True
            except (AttributeError, OSError, sqlite3.Error):
                pass

        try:
            connection.load_extension("vec0")
            return True
        except (AttributeError, OSError, sqlite3.Error):
            return False
    finally:
        try:
            connection.enable_load_extension(False)
        except (AttributeError, sqlite3.Error):
            pass


def connect(
    path: Path | str,
    *,
    migrate_database: bool = True,
    load_vector_extension: bool = True,
) -> sqlite3.Connection:
    """Open a configured connection and optionally migrate its database."""
    database_path = Path(path)
    if str(database_path) != ":memory:":
        database_path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(
        str(database_path),
        timeout=DEFAULT_TIMEOUT_SECONDS,
        check_same_thread=False,
    )
    connection.row_factory = sqlite3.Row
    try:
        connection.execute("PRAGMA journal_mode = WAL")
        connection.execute("PRAGMA synchronous = NORMAL")
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 5000")
        if database_path != Path(":memory:") and database_path.exists():
            result = connection.execute("PRAGMA quick_check").fetchone()[0]
            if result != "ok":
                raise DatabaseIntegrityError(
                    f"Database integrity check failed ({result}). "
                    "Restore a backup from data/backups/."
                )
    except sqlite3.DatabaseError as error:
        connection.close()
        if isinstance(error, DatabaseIntegrityError):
            raise
        if database_path != Path(":memory:"):
            connection.close()
            raise DatabaseIntegrityError(
                "Database integrity check failed. Restore a backup from data/backups/."
            ) from error
        raise
    if load_vector_extension:
        _load_sqlite_vec(connection)
    if migrate_database:
        migrate(connection)
    return connection
