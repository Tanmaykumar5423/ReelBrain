"""TTL-aware key-value repository."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from datetime import UTC, datetime


def utc_now() -> datetime:
    return datetime.now(UTC).replace(microsecond=0)


class KVRepository:
    def __init__(
        self, connection: sqlite3.Connection, *, clock: Callable[[], datetime] = utc_now
    ) -> None:
        self.connection = connection
        self.clock = clock

    def set(self, key: str, value: str, ttl_seconds: int | None = None) -> None:
        expires_at = None
        if ttl_seconds is not None:
            expires_at = self.clock().timestamp() + ttl_seconds
            expires_at = (
                datetime.fromtimestamp(expires_at, UTC)
                .replace(microsecond=0)
                .isoformat()
                .replace("+00:00", "Z")
            )
        self.connection.execute(
            "INSERT INTO kv(key, value, expires_at) VALUES (?, ?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value, "
            "expires_at=excluded.expires_at",
            (key, value, expires_at),
        )
        self.connection.commit()

    def get(self, key: str) -> str | None:
        now = self.clock().isoformat().replace("+00:00", "Z")
        row = self.connection.execute(
            "SELECT value, expires_at FROM kv WHERE key = ?", (key,)
        ).fetchone()
        if row is None:
            return None
        if row["expires_at"] is not None and row["expires_at"] <= now:
            self.connection.execute("DELETE FROM kv WHERE key = ?", (key,))
            self.connection.commit()
            return None
        return row["value"]

    def purge_expired(self) -> int:
        now = self.clock().isoformat().replace("+00:00", "Z")
        cursor = self.connection.execute(
            "DELETE FROM kv WHERE expires_at IS NOT NULL AND expires_at <= ?", (now,)
        )
        self.connection.commit()
        return cursor.rowcount
