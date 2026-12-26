"""Timezone-aware creation and replacement of reminder slots."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable, Iterable
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from reelbrain.bot.render import render_reminder
from reelbrain.db.jobs import iso, utc_now
from reelbrain.db.reminders import RemindersRepository


class ReminderScheduler:
    def __init__(
        self,
        connection: sqlite3.Connection,
        *,
        clock: Callable[[], datetime] = utc_now,
        timezone: str = "Asia/Kolkata",
        offsets_days: Iterable[int] = (3, 1, 0),
        hour_local: int = 9,
    ) -> None:
        self.connection = connection
        self.clock = clock
        self.zone = ZoneInfo(timezone)
        self.offsets_days = tuple(offsets_days)
        self.hour_local = hour_local
        self.repository = RemindersRepository(connection, clock=clock)

    def _at_local(self, day: date) -> datetime:
        return datetime.combine(
            day, time(self.hour_local), tzinfo=self.zone
        ).astimezone(UTC)

    def _cancel_unsent(self, reel_id: int, kind: str | None = None) -> None:
        query = "UPDATE reminders SET cancelled=1 WHERE reel_id=? AND sent_at IS NULL"
        params: list[object] = [reel_id]
        if kind:
            query += " AND kind=?"
            params.append(kind)
        self.connection.execute(query, params)
        self.connection.commit()

    def _create_after_now(
        self, reel_id: int, kind: str, moments: Iterable[datetime]
    ) -> list[int]:
        now = self.clock().astimezone(UTC)
        created = []
        for moment in moments:
            if moment > now:
                created.append(self.repository.create(reel_id, kind, iso(moment)))
        return created

    def sync_deadline(self, reel_id: int) -> list[int]:
        row = self.connection.execute(
            "SELECT deadline, deadline_confidence, status FROM reels WHERE id=?",
            (reel_id,),
        ).fetchone()
        if row is None:
            raise ValueError("Reel does not exist")
        self._cancel_unsent(
            reel_id,
            None if row["status"] in {"done", "archived"} else "deadline",
        )
        if (
            not row["deadline"]
            or row["deadline_confidence"] == "low"
            or row["status"] in {"done", "archived"}
        ):
            return []
        try:
            deadline = date.fromisoformat(str(row["deadline"])[:10])
        except ValueError:
            return []
        moments = (
            self._at_local(deadline - timedelta(days=offset))
            for offset in self.offsets_days
        )
        return self._create_after_now(reel_id, "deadline", moments)

    def create_soft(self, reel_id: int, answer: str) -> int | None:
        normalized = answer.strip().lower().replace("this ", "")
        if normalized == "no date":
            normalized = "none"
        days = {"week": 3, "month": 14}.get(normalized)
        if days is None:
            if normalized == "none":
                self._cancel_unsent(reel_id, "soft")
                self.connection.execute(
                    "UPDATE reels SET time_sensitive=0, timing_asked=1 WHERE id=?",
                    (reel_id,),
                )
                self.connection.commit()
            return None
        self._cancel_unsent(reel_id, "soft")
        self.connection.execute(
            "UPDATE reels SET timing_asked=1 WHERE id=?", (reel_id,)
        )
        self.connection.commit()
        moments = [
            self._at_local(
                self.clock().astimezone(self.zone).date() + timedelta(days=days)
            )
        ]
        created = self._create_after_now(reel_id, "soft", moments)
        return created[0] if created else None

    def mark_timing_asked(self, reel_id: int) -> bool:
        cursor = self.connection.execute(
            "UPDATE reels SET timing_asked=1 WHERE id=? AND timing_asked=0",
            (reel_id,),
        )
        self.connection.commit()
        return cursor.rowcount == 1

    def snooze(self, reminder_id: int) -> int:
        row = self.connection.execute(
            "SELECT reel_id FROM reminders WHERE id=? AND sent_at IS NULL "
            "AND cancelled=0",
            (reminder_id,),
        ).fetchone()
        if row is None:
            raise ValueError("Reminder is unavailable for snoozing")
        self.repository.mark_sent(reminder_id)
        tomorrow = self.clock().astimezone(self.zone).date() + timedelta(days=1)
        moment = self._at_local(tomorrow)
        return self.repository.create(row["reel_id"], "snooze", iso(moment))


class ReminderDispatcher:
    def __init__(
        self,
        connection: sqlite3.Connection,
        *,
        notifier,
        chat_id: int,
        clock: Callable[[], datetime] = utc_now,
        late_grace_minutes: int = 60,
    ) -> None:
        self.connection = connection
        self.notifier = notifier
        self.chat_id = chat_id
        self.clock = clock
        self.late_grace_minutes = late_grace_minutes
        self.repository = RemindersRepository(connection, clock=clock)

    @staticmethod
    def _markup(
        reminder_id: int, reel_id: int
    ) -> dict[str, list[list[dict[str, str]]]]:
        return {
            "inline_keyboard": [
                [
                    {"text": "Done", "callback_data": f"done:{reel_id}"},
                    {"text": "Snooze 1 day", "callback_data": f"snz:{reminder_id}"},
                    {"text": "Open", "callback_data": f"open:{reel_id}"},
                ]
            ]
        }

    async def dispatch(self) -> int:
        rows = self.connection.execute(
            "SELECT reminders.*, reels.title, reels.summary, reels.deadline, reels.url "
            "FROM reminders JOIN reels ON reels.id=reminders.reel_id "
            "WHERE reminders.sent_at IS NULL AND reminders.cancelled=0 "
            "AND reminders.remind_at <= ? ORDER BY reminders.remind_at, reminders.id",
            (iso(self.clock()),),
        ).fetchall()
        sent = 0
        now = self.clock()
        for reminder in rows:
            if not self._claim(reminder["id"]):
                continue
            scheduled = datetime.fromisoformat(
                reminder["remind_at"].replace("Z", "+00:00")
            )
            late = (now - scheduled).total_seconds() > self.late_grace_minutes * 60
            if reminder["deadline"]:
                remaining = (date.fromisoformat(reminder["deadline"]) - now.date()).days
                due_phrase = (
                    "Due today"
                    if remaining == 0
                    else "Due tomorrow"
                    if remaining == 1
                    else f"Due in {remaining} days"
                )
            else:
                due_phrase = "Reminder"
            text = render_reminder(dict(reminder), due_phrase)
            if late:
                text = "(late) " + text
            delivered = False
            try:
                await self.notifier.send(
                    self.chat_id,
                    text,
                    reply_markup=self._markup(reminder["id"], reminder["reel_id"]),
                )
                delivered = True
            finally:
                if not delivered:
                    self._release_claim(reminder["id"])
            self.repository.mark_sent(reminder["id"])
            sent += 1
        return sent

    def _claim(self, reminder_id: int) -> bool:
        now = iso(self.clock())
        self.connection.execute(
            "DELETE FROM kv WHERE key=? AND expires_at <= ?",
            (f"reminder-claim:{reminder_id}", now),
        )
        cursor = self.connection.execute(
            "INSERT OR IGNORE INTO kv(key, value, expires_at) VALUES (?, ?, ?)",
            (
                f"reminder-claim:{reminder_id}",
                "dispatching",
                iso(self.clock() + timedelta(minutes=15)),
            ),
        )
        self.connection.commit()
        return cursor.rowcount == 1

    def _release_claim(self, reminder_id: int) -> None:
        self.connection.execute(
            "DELETE FROM kv WHERE key=?", (f"reminder-claim:{reminder_id}",)
        )
        self.connection.commit()
