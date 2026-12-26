from __future__ import annotations

from types import SimpleNamespace

import pytest

from reelbrain.bot.callbacks import handle_callback
from reelbrain.db.connection import connect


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
async def test_timing_callback_is_acknowledged_and_not_stale():
    connection = connect(":memory:", load_vector_extension=False)
    connection.execute(
        "INSERT INTO reels(id, shortcode, url, title, time_sensitive) "
        "VALUES (1, 'ONE', 'url', 'Timing reel', 1)"
    )
    connection.commit()
    callback = Callback("tim:1:week")

    await handle_callback(
        SimpleNamespace(callback_query=callback),
        SimpleNamespace(bot_data={"db": connection}),
    )

    assert callback.answers == [None]
    assert callback.edits
