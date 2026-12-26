from __future__ import annotations

from types import SimpleNamespace

import pytest

from reelbrain.bot.app import start_command
from reelbrain.db.connection import connect


class FakeMessage:
    def __init__(self) -> None:
        self.replies: list[tuple[str, dict]] = []

    async def reply_text(self, text: str, **kwargs) -> None:
        self.replies.append((text, kwargs))


@pytest.mark.asyncio
async def test_start_reel_deep_link_renders_and_marks_reel_seen():
    connection = connect(":memory:", load_vector_extension=False)
    connection.execute(
        "INSERT INTO reels(id, shortcode, url, title, status) "
        "VALUES (1, 'ONE', 'https://instagram.com/reel/ONE/', 'One', 'new')"
    )
    connection.commit()
    message = FakeMessage()
    update = SimpleNamespace(message=message)
    context = SimpleNamespace(args=["r1"], bot_data={"db": connection})

    await start_command(update, context)

    assert "One" in message.replies[0][0]
    assert message.replies[0][1]["parse_mode"] == "HTML"
    assert (
        connection.execute("SELECT status FROM reels WHERE id=1").fetchone()[0]
        == "seen"
    )


@pytest.mark.asyncio
async def test_start_invalid_deep_link_keeps_generic_response():
    message = FakeMessage()
    await start_command(
        SimpleNamespace(message=message),
        SimpleNamespace(args=["bad"], bot_data={}),
    )
    assert "ReelBrain is running" in message.replies[0][0]
