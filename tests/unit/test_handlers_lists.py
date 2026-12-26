from __future__ import annotations

from types import SimpleNamespace

import pytest

from reelbrain.bot.handlers_lists import handle_cat, handle_recent, handle_unseen
from reelbrain.db.connection import connect


def database():
    connection = connect(":memory:", load_vector_extension=False)
    for reel_id, status in ((1, "new"), (2, "seen"), (3, "new")):
        connection.execute(
            "INSERT INTO reels(id, shortcode, url, title, category, status, saved_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                reel_id,
                f"C{reel_id}",
                f"https://instagram.test/{reel_id}",
                f"Reel {reel_id}",
                "career",
                status,
                f"2026-10-{reel_id:02d}T08:00:00Z",
            ),
        )
    connection.commit()
    return connection


class Message:
    def __init__(self):
        self.replies = []

    async def reply_text(self, text, **kwargs):
        self.replies.append((text, kwargs))


@pytest.mark.asyncio
async def test_recent_is_newest_first_and_unseen_is_oldest_first():
    connection = database()
    context = SimpleNamespace(args=[], bot_data={"db": connection})

    recent = Message()
    await handle_recent(SimpleNamespace(message=recent), context)
    assert "Reel 3" in recent.replies[0][0]
    assert recent.replies[0][0].index("Reel 3") < recent.replies[0][0].index("Reel 1")

    unseen = Message()
    await handle_unseen(SimpleNamespace(message=unseen), context)
    assert unseen.replies[0][0].index("Reel 1") < unseen.replies[0][0].index("Reel 3")


@pytest.mark.asyncio
async def test_cat_without_argument_shows_categories_and_counts():
    connection = database()
    message = Message()
    await handle_cat(
        SimpleNamespace(message=message),
        SimpleNamespace(args=[], bot_data={"db": connection}),
    )

    assert "career" in message.replies[0][0]
    assert "3" in message.replies[0][0]
