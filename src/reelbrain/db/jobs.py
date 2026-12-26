"""Durable job queue repository."""

from __future__ import annotations

import random
import sqlite3
from collections.abc import Callable
from datetime import UTC, datetime, timedelta


def utc_now() -> datetime:
    return datetime.now(UTC).replace(microsecond=0)


def iso(value: datetime) -> str:
    return (
        value.astimezone(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    )


class JobsRepository:
    def __init__(
        self,
        connection: sqlite3.Connection,
        *,
        clock: Callable[[], datetime] = utc_now,
        random_source: Callable[[], float] = random.random,
    ) -> None:
        self.connection = connection
        self.clock = clock
        self.random_source = random_source

    def enqueue(
        self, reel_id: int, priority: int = 10, next_run_at: str | None = None
    ) -> int:
        cursor = self.connection.execute(
            "INSERT INTO jobs(reel_id, priority, next_run_at) "
            "VALUES (?, ?, COALESCE(?, ?))",
            (reel_id, priority, next_run_at, iso(self.clock())),
        )
        self.connection.commit()
        return int(cursor.lastrowid)

    def claim(self) -> sqlite3.Row | None:
        now = iso(self.clock())
        cursor = self.connection.execute(
            "UPDATE jobs SET status='running', started_at=?, attempts=attempts+1 "
            "WHERE id = (SELECT id FROM jobs WHERE status='queued' "
            "AND next_run_at <= ? ORDER BY priority DESC, id LIMIT 1) RETURNING *",
            (now, now),
        )
        row = cursor.fetchone()
        self.connection.commit()
        return row

    def mark_done(self, job_id: int) -> None:
        self.connection.execute(
            "UPDATE jobs SET status='done', finished_at=? WHERE id = ?",
            (iso(self.clock()), job_id),
        )
        self.connection.commit()

    def reschedule(
        self,
        job_id: int,
        *,
        attempts: int,
        base_seconds: int = 120,
        max_seconds: int = 21600,
        error: str | None = None,
    ) -> None:
        delay = min(base_seconds * (2 ** max(attempts - 1, 0)), max_seconds)
        delay = delay * (0.8 + 0.4 * self.random_source())
        next_run = iso(self.clock() + timedelta(seconds=delay))
        self.connection.execute(
            "UPDATE jobs SET status='queued', next_run_at=?, last_error=?, "
            "started_at=NULL WHERE id = ?",
            (next_run, error, job_id),
        )
        self.connection.commit()

    def mark_failed(self, job_id: int, error: str | None = None) -> None:
        self.connection.execute(
            "UPDATE jobs SET status='failed', finished_at=?, last_error=? WHERE id = ?",
            (iso(self.clock()), error, job_id),
        )
        self.connection.commit()

    def recover_stale(self, older_than_seconds: int = 900) -> int:
        cutoff = iso(self.clock() - timedelta(seconds=older_than_seconds))
        cursor = self.connection.execute(
            "UPDATE jobs SET status='queued', started_at=NULL "
            "WHERE status='running' AND started_at < ?",
            (cutoff,),
        )
        self.connection.commit()
        return cursor.rowcount
