from __future__ import annotations

from datetime import datetime
from types import SimpleNamespace

import pytest

from reelbrain.bot.handlers_lists import handle_due
from reelbrain.db.connection import connect


class Message:
    def __init__(self):
        self.replies = []

    async def reply_text(self, text, **kwargs):
        self.replies.append((text, kwargs))


@pytest.mark.asyncio
async def test_due_lists_next_fourteen_days_soonest_first_and_excludes_closed():
    connection = connect(":memory:", load_vector_extension=False)
    for reel_id, deadline, status in (
        (1, "2026-11-03", "new"),
        (2, "2026-11-10", "seen"),
        (3, "2026-11-04", "done"),
        (4, "2026-11-30", "new"),
        (5, "2026-11-05", "archived"),
    ):
        connection.execute(
            "INSERT INTO reels(id, shortcode, url, title, deadline, status) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (reel_id, f"C{reel_id}", "url", f"Reel {reel_id}", deadline, status),
        )
    connection.commit()
    message = Message()

    await handle_due(
        SimpleNamespace(message=message),
        SimpleNamespace(
            bot_data={
                "db": connection,
                "clock": lambda: datetime.fromisoformat("2026-11-01T10:00:00+05:30"),
            }
        ),
    )

    text = message.replies[0][0]
    assert text.index("Reel 1") < text.index("Reel 2")
    assert "Reel 3" not in text
    assert "Reel 4" not in text
    assert "Reel 5" not in text


@pytest.mark.asyncio
async def test_due_escapes_reel_fields_and_uses_injected_timezone():
    connection = connect(":memory:", load_vector_extension=False)
    connection.execute(
        "INSERT INTO reels(id, shortcode, url, title, category, deadline, status) "
        "VALUES (1, 'C1', 'url', 'R&D <guide>', 'career & more', '2026-11-02', 'new')"
    )
    connection.commit()
    message = Message()

    await handle_due(
        SimpleNamespace(message=message),
        SimpleNamespace(
            bot_data={
                "db": connection,
                "timezone": "UTC",
                "clock": lambda: datetime.fromisoformat("2026-11-01T23:30:00+00:00"),
            }
        ),
    )

    assert "R&amp;D &lt;guide&gt;" in message.replies[0][0]
    assert "career &amp; more" in message.replies[0][0]
