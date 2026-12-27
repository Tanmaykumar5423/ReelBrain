from __future__ import annotations

import sqlite3

import pytest

from reelbrain.db.migrate import migrate


def _tables(connection: sqlite3.Connection) -> set[str]:
    rows = connection.execute(
        "SELECT name FROM sqlite_master WHERE type IN ('table', 'view')"
    )
    return {row[0] for row in rows}


def _insert_reel(connection: sqlite3.Connection, shortcode: str = "ABC123") -> int:
    cursor = connection.execute(
        "INSERT INTO reels(shortcode, url, title, summary, caption) "
        "VALUES (?, ?, ?, ?, ?)",
        (
            shortcode,
            f"https://www.instagram.com/reel/{shortcode}/",
            "Binary search patterns",
            "Find values in sorted arrays",
            "Search a sorted list efficiently",
        ),
    )
    connection.commit()
    return int(cursor.lastrowid)


@pytest.fixture
def migrated_db() -> sqlite3.Connection:
    connection = sqlite3.connect(":memory:")
    connection.execute("PRAGMA foreign_keys = ON")
    migrate(connection)
    return connection


def test_fresh_migration_creates_schema_at_latest_version(migrated_db) -> None:
    assert migrated_db.execute("PRAGMA user_version").fetchone()[0] == 4
    assert {
        "reels",
        "jobs",
        "reminders",
        "provider_state",
        "provider_usage",
        "kv",
        "reels_fts",
        "reel_embeddings",
    } <= _tables(migrated_db)


def test_version_two_database_adds_provider_attempt_counters() -> None:
    connection = sqlite3.connect(":memory:")
    connection.execute(
        "CREATE TABLE provider_usage ("
        "provider TEXT NOT NULL, day TEXT NOT NULL, "
        "requests INTEGER NOT NULL DEFAULT 0, tokens INTEGER NOT NULL DEFAULT 0, "
        "PRIMARY KEY(provider, day))"
    )
    connection.execute("PRAGMA user_version = 2")

    migrate(connection)

    columns = {
        row[1] for row in connection.execute("PRAGMA table_info(provider_usage)")
    }
    assert {"attempts", "rate_limits"} <= columns
    assert connection.execute("PRAGMA user_version").fetchone()[0] == 4


def test_version_three_database_normalizes_language_metadata() -> None:
    connection = sqlite3.connect(":memory:")
    connection.execute(
        "CREATE TABLE reels (id INTEGER PRIMARY KEY, source_language TEXT)"
    )
    connection.executemany(
        "INSERT INTO reels(id, source_language) VALUES (?, ?)",
        [
            (1, "English"),
            (2, "Hindi"),
            (3, "en"),
            (4, "hi_IN"),
            (5, "Hinglish"),
            (6, None),
        ],
    )
    connection.execute("PRAGMA user_version = 3")

    migrate(connection)

    values = [
        row[0]
        for row in connection.execute("SELECT source_language FROM reels ORDER BY id")
    ]
    assert values == ["en", "hi", "en", "hi", "hi-latn", None]
    assert connection.execute("PRAGMA user_version").fetchone()[0] == 4


def test_running_migrations_twice_is_noop(migrated_db) -> None:
    _insert_reel(migrated_db)
    before = migrated_db.execute(
        "SELECT name, sql FROM sqlite_master WHERE sql IS NOT NULL ORDER BY name"
    ).fetchall()

    migrate(migrated_db)

    after = migrated_db.execute(
        "SELECT name, sql FROM sqlite_master WHERE sql IS NOT NULL ORDER BY name"
    ).fetchall()
    assert before == after
    assert migrated_db.execute("SELECT count(*) FROM reels").fetchone()[0] == 1


def test_fts_triggers_follow_insert_update_and_delete(migrated_db) -> None:
    reel_id = _insert_reel(migrated_db)
    found = migrated_db.execute(
        "SELECT rowid FROM reels_fts WHERE reels_fts MATCH ?", ("binary",)
    ).fetchall()
    assert found == [(reel_id,)]

    migrated_db.execute(
        "UPDATE reels SET title = ?, summary = ? WHERE id = ?",
        ("Referral email", "Ask alumni for a referral", reel_id),
    )
    migrated_db.commit()
    assert (
        migrated_db.execute(
            "SELECT count(*) FROM reels_fts WHERE reels_fts MATCH ?", ("binary",)
        ).fetchone()[0]
        == 0
    )
    assert (
        migrated_db.execute(
            "SELECT count(*) FROM reels_fts WHERE reels_fts MATCH ?", ("referral",)
        ).fetchone()[0]
        == 1
    )

    migrated_db.execute("DELETE FROM reels WHERE id = ?", (reel_id,))
    migrated_db.commit()
    assert (
        migrated_db.execute(
            "SELECT count(*) FROM reels_fts WHERE reels_fts MATCH ?", ("referral",)
        ).fetchone()[0]
        == 0
    )


def test_foreign_keys_cascade_jobs_reminders_and_vectors(migrated_db) -> None:
    reel_id = _insert_reel(migrated_db)
    migrated_db.execute("INSERT INTO jobs(reel_id) VALUES (?)", (reel_id,))
    migrated_db.execute(
        "INSERT INTO reminders(reel_id, kind, remind_at) VALUES (?, ?, ?)",
        (reel_id, "deadline", "2026-11-20T03:30:00Z"),
    )
    migrated_db.execute(
        "INSERT INTO reel_embeddings(reel_id, vec) VALUES (?, ?)",
        (reel_id, b"\x00"),
    )
    migrated_db.execute("DELETE FROM reels WHERE id = ?", (reel_id,))
    migrated_db.commit()

    for table in ("jobs", "reminders", "reel_embeddings"):
        assert (
            migrated_db.execute(
                f"SELECT count(*) FROM {table} WHERE reel_id = ?", (reel_id,)
            ).fetchone()[0]
            == 0
        )
