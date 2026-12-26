"""Timing-question flow for ambiguous time-sensitive reels."""

from __future__ import annotations

import sqlite3
from collections.abc import Awaitable, Callable
from datetime import date, timedelta

from reelbrain.db.kv import KVRepository

from .reminders import ReminderScheduler


class TimingFlow:
    def __init__(
        self,
        connection: sqlite3.Connection,
        *,
        scheduler: ReminderScheduler,
    ) -> None:
        self.connection = connection
        self.scheduler = scheduler
        self.kv = KVRepository(connection)

    async def ask_if_needed(
        self,
        reel_id: int,
        send: Callable[..., Awaitable[None]],
    ) -> bool:
        row = self.connection.execute(
            "SELECT * FROM reels WHERE id=?", (reel_id,)
        ).fetchone()
        if (
            row is None
            or not row["time_sensitive"]
            or row["timing_asked"]
            or (row["deadline"] and row["deadline_confidence"] != "low")
        ):
            return False
        if not self.scheduler.mark_timing_asked(reel_id):
            return False
        buttons = {
            "inline_keyboard": [
                [
                    {"text": "This week", "callback_data": f"tim:{reel_id}:week"},
                    {"text": "This month", "callback_data": f"tim:{reel_id}:month"},
                ],
                [
                    {"text": "No date", "callback_data": f"tim:{reel_id}:none"},
                    {
                        "text": "Different date",
                        "callback_data": f"tim:{reel_id}:diff",
                    },
                ],
            ]
        }
        await send(
            f"When does “{row['title'] or 'this reel'}” matter?",
            reply_markup=buttons,
        )
        return True

    def answer(self, reel_id: int, answer: str) -> int | None:
        return self.scheduler.create_soft(reel_id, answer)

    def begin_different_date(self, reel_id: int) -> None:
        self.connection.execute("DELETE FROM kv WHERE key LIKE 'timing-pending:%'")
        self.connection.commit()
        self.kv.set("timing-pending", str(reel_id), ttl_seconds=3600)

    def pending_reel_id(self) -> int | None:
        value = self.kv.get("timing-pending")
        return int(value) if value is not None else None

    def accept_date(self, reel_id: int, value: str) -> bool:
        if self.kv.get("timing-pending") != str(reel_id):
            return False
        try:
            parsed = date.fromisoformat(value.strip())
        except ValueError:
            return False
        today = self.scheduler.clock().astimezone(self.scheduler.zone).date()
        if parsed < today or parsed > today + timedelta(days=400):
            return False
        if (
            self.connection.execute(
                "SELECT 1 FROM reels WHERE id=?", (reel_id,)
            ).fetchone()
            is None
        ):
            self.kv.set("timing-pending", "", ttl_seconds=1)
            return False
        self.connection.execute(
            "UPDATE reels SET deadline=?, deadline_confidence='high', "
            "time_sensitive=1 WHERE id=?",
            (parsed.isoformat(), reel_id),
        )
        self.connection.commit()
        self.kv.set("timing-pending", "", ttl_seconds=1)
        self.scheduler.sync_deadline(reel_id)
        return True
