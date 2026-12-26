"""Reminder repository operations."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from datetime import datetime, timedelta

from .jobs import iso, utc_now


class RemindersRepository:
    def __init__(
        self, connection: sqlite3.Connection, *, clock: Callable[[], datetime] = utc_now
    ) -> None:
        self.connection = connection
        self.clock = clock

    def create(self, reel_id: int, kind: str, remind_at: str) -> int:
        cursor = self.connection.execute(
            "INSERT INTO reminders(reel_id, kind, remind_at) VALUES (?, ?, ?)",
            (reel_id, kind, remind_at),
        )
        self.connection.commit()
        return int(cursor.lastrowid)

    def due(self) -> list[sqlite3.Row]:
        return list(
            self.connection.execute(
                "SELECT * FROM reminders WHERE sent_at IS NULL AND cancelled = 0 "
                "AND remind_at <= ? ORDER BY remind_at, id",
                (iso(self.clock()),),
            )
        )

    def mark_sent(self, reminder_id: int) -> None:
        self.connection.execute(
            "UPDATE reminders SET sent_at=? WHERE id=?",
            (iso(self.clock()), reminder_id),
        )
        self.connection.commit()

    def cancel_for_reel(self, reel_id: int) -> None:
        self.connection.execute(
            "UPDATE reminders SET cancelled=1 WHERE reel_id=? AND sent_at IS NULL",
            (reel_id,),
        )
        self.connection.commit()

    def snooze(self, reminder_id: int) -> int:
        row = self.connection.execute(
            "SELECT reel_id FROM reminders WHERE id=? AND sent_at IS NULL "
            "AND cancelled=0",
            (reminder_id,),
        ).fetchone()
        if row is None:
            raise ValueError("Reminder is unavailable for snoozing")
        self.mark_sent(reminder_id)
        tomorrow = (self.clock() + timedelta(days=1)).replace(
            hour=9, minute=0, second=0, microsecond=0
        )
        return self.create(row["reel_id"], "snooze", iso(tomorrow))
