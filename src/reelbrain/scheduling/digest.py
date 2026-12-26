"""Weekly digest generation and duplicate-protected delivery."""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from reelbrain.bot.render import escape
from reelbrain.db.kv import KVRepository


def _truncate_html(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    tokens = re.findall(r"&(?:#\d+|#x[0-9A-Fa-f]+|[A-Za-z]+);|.", text)
    result = ""
    for token in tokens:
        if len(result) + len(token) > max(0, limit - 1):
            break
        result += token
    return result + "…"


class DigestService:
    def __init__(
        self,
        connection: sqlite3.Connection,
        *,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        timezone: str = "Asia/Kolkata",
        bot_username: str | None = None,
        unseen_after_days: int = 7,
    ) -> None:
        self.connection = connection
        self.clock = clock
        self.zone = ZoneInfo(timezone)
        self.bot_username = bot_username
        self.unseen_after_days = unseen_after_days
        self.kv = KVRepository(connection, clock=clock)

    def _sections(self) -> list[str]:
        now = self.clock().astimezone(self.zone)
        today = now.date()
        due_end = today + timedelta(days=7)
        sections: list[str] = []
        due = self.connection.execute(
            "SELECT * FROM reels WHERE deadline BETWEEN ? AND ? "
            "AND status IN ('new','seen') ORDER BY deadline, id",
            (today.isoformat(), due_end.isoformat()),
        ).fetchall()
        if due:
            lines = ["<b>Due soon</b>"]
            for row in due:
                lines.append(
                    f"• {escape(row['title'] or 'Untitled reel')}: "
                    f"{escape(row['deadline'])}"
                )
            sections.append("\n".join(lines))

        week_start = (
            (now.astimezone(UTC) - timedelta(days=7)).isoformat().replace("+00:00", "Z")
        )
        fresh = self.connection.execute(
            "SELECT * FROM reels WHERE saved_at >= ? AND status IN ('new','seen') "
            "ORDER BY saved_at DESC, id DESC",
            (week_start,),
        ).fetchall()
        if fresh:
            lines = [f"<b>New this week</b> ({len(fresh)})"]
            grouped: dict[str, list[sqlite3.Row]] = {}
            for row in fresh:
                grouped.setdefault(row["category"] or "Other", []).append(row)
            for category, rows in sorted(grouped.items()):
                lines.append(f"{escape(category)} ({len(rows)})")
                lines.extend(self._title_link(row) for row in rows)
            sections.append("\n".join(lines))

        cutoff = (today - timedelta(days=self.unseen_after_days)).isoformat()
        unseen = self.connection.execute(
            "SELECT * FROM reels WHERE status='new' AND saved_at < ? "
            "ORDER BY saved_at ASC, id ASC",
            (cutoff,),
        ).fetchall()
        if unseen:
            lines = [f"<b>Saved but never opened</b> ({len(unseen)})"]
            lines.extend(
                f"• {escape(row['title'] or 'Untitled reel')}" for row in unseen[:5]
            )
            if len(unseen) > 5:
                lines.append(f"+{len(unseen) - 5} more, use /unseen")
            sections.append("\n".join(lines))
        return sections

    def messages(self) -> list[str]:
        sections = self._sections()
        if not sections:
            return []
        header = "<b>Your week in reels</b>"
        messages: list[str] = []
        current = header
        for section in sections:
            for index, line in enumerate(section.splitlines()):
                separator = "\n\n" if index == 0 else "\n"
                if (
                    len(current) + len(separator) + len(line) > 4096
                    and current != header
                ):
                    messages.append(current)
                    current = header
                available = 4096 - len(current) - len(separator)
                if len(line) > available:
                    anchor_start = line.find('">')
                    anchor_end = line.rfind("</a>")
                    if anchor_start >= 0 and anchor_end > anchor_start:
                        anchor_start += 2
                        fixed_length = len(line) - (anchor_end - anchor_start)
                        title_length = max(0, available - fixed_length - 1)
                        title = _truncate_html(
                            line[anchor_start:anchor_end], title_length
                        )
                        line = line[:anchor_start] + title + line[anchor_end:]
                    else:
                        line = _truncate_html(line, available)
                current = f"{current}{separator}{line}"
        messages.append(current)
        return messages

    def _title_link(self, row: sqlite3.Row) -> str:
        title = escape(row["title"] or "Untitled reel")
        if not self.bot_username:
            return f"• {title}"
        username = escape(self.bot_username)
        return f'• <a href="https://t.me/{username}?start=r{row["id"]}">{title}</a>'

    async def send(self, send: Callable[..., Awaitable[None]]) -> bool:
        week = self.clock().astimezone(self.zone).strftime("%Y-%W")
        key = f"digest-sent:{week}"
        now = self.clock().isoformat().replace("+00:00", "Z")
        claim = self.connection.execute(
            "DELETE FROM kv WHERE key = ? AND value = 'sending' "
            "AND expires_at IS NOT NULL AND expires_at <= ?",
            (key, now),
        )
        del claim
        expires_at = (
            (self.clock() + timedelta(minutes=15)).isoformat().replace("+00:00", "Z")
        )
        claim = self.connection.execute(
            "INSERT OR IGNORE INTO kv(key, value, expires_at) VALUES (?, ?, ?)",
            (key, "sending", expires_at),
        )
        self.connection.commit()
        if claim.rowcount != 1:
            return False
        messages = self.messages()
        if not messages:
            self.connection.execute("DELETE FROM kv WHERE key=?", (key,))
            self.connection.commit()
            return False
        delivered = False
        try:
            for message in messages:
                await send(message, parse_mode="HTML")
            delivered = True
        finally:
            if delivered:
                self.kv.set(key, "1")
            else:
                self.connection.execute("DELETE FROM kv WHERE key=?", (key,))
                self.connection.commit()
        return True
