from __future__ import annotations

from types import SimpleNamespace

import pytest

from reelbrain.bot.handlers_capture import capture_message
from reelbrain.db.connection import connect


class FakeMessage:
    def __init__(self, connection, text: str) -> None:
        self.connection = connection
        self.text = text
        self.replies: list[str] = []
        self.count_at_reply: list[tuple[int, int]] = []

    async def reply_text(self, text: str) -> None:
        self.replies.append(text)
        self.count_at_reply.append(
            (
                self.connection.execute("SELECT COUNT(*) FROM reels").fetchone()[0],
                self.connection.execute("SELECT COUNT(*) FROM jobs").fetchone()[0],
            )
        )


def make_context(connection):
    return SimpleNamespace(bot_data={"db": connection})


@pytest.mark.asyncio
async def test_duplicate_url_creates_one_reel_and_one_job_before_ack() -> None:
    connection = connect(":memory:", load_vector_extension=False)
    connection.execute(
        "INSERT INTO reels(shortcode, url) VALUES (?, ?)",
        ("ONE", "https://www.instagram.com/reel/ONE/"),
    )
    connection.commit()
    message = FakeMessage(
        connection,
        "https://instagram.com/reel/ONE/?a=1",
    )
    update = SimpleNamespace(message=message)

    await capture_message(update, make_context(connection))

    assert connection.execute("SELECT COUNT(*) FROM reels").fetchone()[0] == 1
    assert connection.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == 0
    assert message.count_at_reply == [(1, 0)]
    assert message.replies[0] == "1 already saved."


@pytest.mark.asyncio
async def test_multiple_urls_are_saved_in_one_capture() -> None:
    connection = connect(":memory:", load_vector_extension=False)
    message = FakeMessage(
        connection,
        "https://instagram.com/reel/ONE/ and https://instagram.com/p/TWO/",
    )

    await capture_message(
        SimpleNamespace(message=message),
        make_context(connection),
    )

    assert connection.execute("SELECT COUNT(*) FROM reels").fetchone()[0] == 2
    assert connection.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == 2
    assert message.count_at_reply == [(2, 2)]


@pytest.mark.asyncio
async def test_unsupported_text_does_not_write_and_explains_supported_input() -> None:
    connection = connect(":memory:", load_vector_extension=False)
    message = FakeMessage(connection, "not an Instagram link")

    await capture_message(
        SimpleNamespace(message=message),
        make_context(connection),
    )

    assert message.count_at_reply == [(0, 0)]
    assert "Nothing matched" in message.replies[0]
