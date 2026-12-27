"""SQLite schema migrations."""

from __future__ import annotations

import sqlite3
from pathlib import Path

SCHEMA_PATH = Path(__file__).with_name("schema.sql")
LATEST_VERSION = 4


class MigrationError(RuntimeError):
    """Raised when a database migration cannot be applied."""


def _try_create_sqlite_vec(connection: sqlite3.Connection) -> None:
    try:
        connection.execute(
            "CREATE VIRTUAL TABLE IF NOT EXISTS reels_vec "
            "USING vec0(embedding float[384])"
        )
    except sqlite3.Error:
        # sqlite-vec is optional; reel_embeddings is the portable fallback.
        return


def _normalize_source_languages(connection: sqlite3.Connection) -> None:
    """Normalize legacy language names/locales to compact codes (e.g. en, hi)."""
    from reelbrain.languages import normalize_language

    has_reels = connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='reels'"
    ).fetchone()
    if has_reels is None:
        return
    rows = connection.execute(
        "SELECT id, source_language FROM reels "
        "WHERE source_language IS NOT NULL AND TRIM(source_language) != ''"
    ).fetchall()
    for reel_id, value in rows:
        normalized = normalize_language(value)
        if normalized and normalized != value:
            connection.execute(
                "UPDATE reels SET source_language = ? WHERE id = ?",
                (normalized, reel_id),
            )


def migrate(connection: sqlite3.Connection) -> None:
    """Create or upgrade a database to the latest schema version."""
    try:
        current_version = connection.execute("PRAGMA user_version").fetchone()[0]
        if current_version > LATEST_VERSION:
            raise MigrationError(
                f"Database version {current_version} is newer than supported "
                f"version {LATEST_VERSION}"
            )
        if current_version < 1:
            schema = SCHEMA_PATH.read_text(encoding="utf-8")
            connection.executescript(schema)
            _try_create_sqlite_vec(connection)
            connection.execute(f"PRAGMA user_version = {LATEST_VERSION}")
            current_version = LATEST_VERSION
        elif current_version < 2:
            connection.execute("ALTER TABLE reels ADD COLUMN import_batch TEXT")
            connection.execute("PRAGMA user_version = 2")
            current_version = 2
        if current_version < 3:
            connection.execute(
                "ALTER TABLE provider_usage ADD COLUMN attempts "
                "INTEGER NOT NULL DEFAULT 0"
            )
            connection.execute(
                "ALTER TABLE provider_usage ADD COLUMN rate_limits "
                "INTEGER NOT NULL DEFAULT 0"
            )
            connection.execute("PRAGMA user_version = 3")
            current_version = 3
        if current_version < 4:
            _normalize_source_languages(connection)
            connection.execute("PRAGMA user_version = 4")
        connection.commit()
    except (OSError, sqlite3.Error) as error:
        connection.rollback()
        raise MigrationError(f"Database migration failed: {error}") from error


def migrate_path(path: Path | str) -> sqlite3.Connection:
    """Open a database path, migrate it, and return the open connection."""
    connection = sqlite3.connect(path)
    connection.execute("PRAGMA foreign_keys = ON")
    migrate(connection)
    return connection
