from __future__ import annotations

from datetime import datetime
from types import SimpleNamespace

import pytest

from reelbrain.bot.callbacks import handle_callback
from reelbrain.db.connection import connect


def database():
    connection = connect(":memory:", load_vector_extension=False)
    connection.execute(
        "INSERT INTO reels(id, shortcode, url, title, status) "
        "VALUES (1, 'ONE', 'url', 'Reminder reel', 'new')"
    )
    connection.execute(
        "INSERT INTO reminders(id, reel_id, kind, remind_at) "
        "VALUES (7, 1, 'deadline', '2026-11-25T03:30:00Z')"
    )
    connection.commit()
    return connection


class Callback:
    def __init__(self, data):
        self.data = data
        self.answers = []
        self.edits = []

    async def answer(self, text=None):
        self.answers.append(text)

    async def edit_message_text(self, text, **kwargs):
        self.edits.append((text, kwargs))


@pytest.mark.asyncio
async def test_done_marks_reel_done_and_cancels_unsent_reminders():
    connection = database()
    callback = Callback("done:1")

    await handle_callback(
        SimpleNamespace(callback_query=callback),
        SimpleNamespace(bot_data={"db": connection}),
    )

    assert (
        connection.execute("SELECT status FROM reels WHERE id=1").fetchone()[0]
        == "done"
    )
    assert (
        connection.execute("SELECT cancelled FROM reminders WHERE id=7").fetchone()[0]
        == 1
    )
    assert callback.answers == [None]
    assert callback.edits


@pytest.mark.asyncio
async def test_snooze_marks_current_sent_and_creates_next_local_morning():
    connection = database()
    callback = Callback("snz:7")

    await handle_callback(
        SimpleNamespace(callback_query=callback),
        SimpleNamespace(
            bot_data={
                "db": connection,
                "clock": lambda: datetime.fromisoformat("2026-11-24T10:00:00+00:00"),
            }
        ),
    )

    assert connection.execute("SELECT sent_at FROM reminders WHERE id=7").fetchone()[0]
    assert (
        connection.execute(
            "SELECT remind_at FROM reminders WHERE kind='snooze'"
        ).fetchone()[0]
        == "2026-11-25T03:30:00Z"
    )


@pytest.mark.asyncio
async def test_malformed_done_callback_has_no_side_effect():
    connection = database()
    callback = Callback("done:1:unexpected")

    await handle_callback(
        SimpleNamespace(callback_query=callback),
        SimpleNamespace(bot_data={"db": connection}),
    )

    assert callback.answers == ["That's no longer available"]
    assert (
        connection.execute("SELECT status FROM reels WHERE id=1").fetchone()[0] == "new"
    )
