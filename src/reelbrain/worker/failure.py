"""One-time notification delivery for permanently failed reels."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable

from reelbrain.bot.render import render_failure
from reelbrain.db.kv import KVRepository


def make_failure_notifier(
    connection: sqlite3.Connection,
    deliver: Callable[[str], None],
) -> Callable[[sqlite3.Row, str], None]:
    """Create a notifier deduplicated across jobs for the same reel."""
    values = KVRepository(connection)

    def notify(job: sqlite3.Row, _error: str) -> None:
        reel_id = int(job["reel_id"])
        key = f"failure-notified:{reel_id}"
        if values.get(key):
            return
        row = connection.execute(
            "SELECT url FROM reels WHERE id=?", (reel_id,)
        ).fetchone()
        if row is None:
            return
        deliver(render_failure(job["attempts"], row["url"]))
        values.set(key, "1")

    return notify
