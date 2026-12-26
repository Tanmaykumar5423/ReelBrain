from __future__ import annotations

from types import SimpleNamespace

import pytest

from reelbrain.bot.callbacks import handle_callback
from reelbrain.bot.handlers_search import handle_search
from reelbrain.db.connection import connect
from reelbrain.db.kv import KVRepository


def database():
    connection = connect(":memory:", load_vector_extension=False)
    for reel_id in range(1, 7):
        connection.execute(
            "INSERT INTO reels(id, shortcode, url, title, summary, category, saved_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                reel_id,
                f"CODE{reel_id}",
                f"https://instagram.test/{reel_id}",
                f"Reel {reel_id}",
                "searchable summary",
                "career",
                f"2026-10-{reel_id:02d}T08:00:00Z",
            ),
        )
    connection.commit()
    return connection


class Message:
    def __init__(self, text: str):
        self.text = text
        self.replies = []

    async def reply_text(self, text, **kwargs):
        self.replies.append((text, kwargs))


class Callback:
    def __init__(self, data: str):
        self.data = data
        self.answers = []
        self.edits = []

    async def answer(self, text=None):
        self.answers.append(text)

    async def edit_message_text(self, text, **kwargs):
        self.edits.append((text, kwargs))


@pytest.mark.asyncio
async def test_search_renders_numbered_buttons_and_more_session():
    message = Message("career")
    context = SimpleNamespace(
        args=[],
        bot_data={
            "db": database(),
            "search": lambda _connection, _query, **_kwargs: [
                row for row in _connection.execute("SELECT * FROM reels ORDER BY id")
            ],
        },
    )

    await handle_search(SimpleNamespace(message=message), context)

    text, options = message.replies[0]
    assert "6 results" in text
    keyboard = options["reply_markup"].inline_keyboard
    assert [button.text for button in keyboard[0]] == ["1", "2", "3", "4", "5"]
    assert keyboard[-1][0].text == "More"


@pytest.mark.asyncio
async def test_plain_text_search_uses_message_text_and_no_more_for_short_result():
    message = Message("career")
    context = SimpleNamespace(
        args=[],
        bot_data={
            "db": database(),
            "search": lambda _connection, _query, **_kwargs: list(
                _connection.execute("SELECT * FROM reels WHERE id = 1")
            ),
        },
    )

    await handle_search(SimpleNamespace(message=message), context)

    assert all(
        button.text != "More"
        for row in message.replies[0][1]["reply_markup"].inline_keyboard
        for button in row
    )


@pytest.mark.asyncio
async def test_open_result_marks_new_reel_seen():
    connection = database()
    callback = Callback("open:1")
    await handle_callback(
        SimpleNamespace(callback_query=callback),
        SimpleNamespace(bot_data={"db": connection}),
    )

    assert (
        connection.execute("SELECT status FROM reels WHERE id = 1").fetchone()[0]
        == "seen"
    )
    assert callback.edits


@pytest.mark.asyncio
async def test_expired_more_session_is_reported():
    connection = database()
    key = "search:expired"
    KVRepository(connection).set(key, '{"query":"career","offset":5}', ttl_seconds=0)
    callback = Callback("more:search:expired")

    await handle_callback(
        SimpleNamespace(callback_query=callback),
        SimpleNamespace(bot_data={"db": connection}),
    )

    assert callback.answers == ["That search has expired. Please search again."]
