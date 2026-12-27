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


@pytest.mark.asyncio
async def test_facebook_reel_capture_stores_namespaced_shortcode_and_queues() -> None:
    connection = connect(":memory:", load_vector_extension=False)
    message = FakeMessage(
        connection,
        "https://m.facebook.com/reel/636216875539019/?ref=share",
    )

    await capture_message(
        SimpleNamespace(message=message),
        make_context(connection),
    )

    row = connection.execute(
        "SELECT shortcode, url, source, processing_state FROM reels"
    ).fetchone()
    assert tuple(row) == (
        "fb_636216875539019",
        "https://www.facebook.com/reel/636216875539019/",
        "telegram",
        "pending",
    )
    job = connection.execute("SELECT status, priority FROM jobs").fetchone()
    assert tuple(job) == ("queued", 10)
    assert message.count_at_reply == [(1, 1)]
    assert message.replies[0] == "Saved 1 reel."


@pytest.mark.asyncio
async def test_mixed_instagram_and_facebook_capture_deduplicates_variants() -> None:
    connection = connect(":memory:", load_vector_extension=False)
    message = FakeMessage(
        connection,
        "https://www.facebook.com/reel/111/ and "
        "https://www.facebook.com/watch/?v=111&ref=share and "
        "https://www.instagram.com/reel/IG_ONE/",
    )

    await capture_message(
        SimpleNamespace(message=message),
        make_context(connection),
    )

    shortcodes = [
        row["shortcode"]
        for row in connection.execute("SELECT shortcode FROM reels ORDER BY id")
    ]
    assert shortcodes == ["fb_111", "IG_ONE"]
    assert connection.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == 2
    assert message.replies[0] == "Saved 2 reels."


@pytest.mark.asyncio
async def test_facebook_share_link_resolves_and_saves_through_capture() -> None:
    connection = connect(":memory:", load_vector_extension=False)
    message = FakeMessage(connection, "https://www.facebook.com/share/r/CODE1/")
    context = SimpleNamespace(
        bot_data={
            "db": connection,
            "share_resolver": lambda _: ("https://www.facebook.com/reel/222/?rdid=abc"),
        }
    )

    await capture_message(SimpleNamespace(message=message), context)

    row = connection.execute("SELECT shortcode, url FROM reels").fetchone()
    assert tuple(row) == (
        "fb_222",
        "https://www.facebook.com/reel/222/",
    )
    assert message.replies == ["Saved 1 reel."]
    assert message.count_at_reply == [(1, 1)]


@pytest.mark.asyncio
async def test_existing_facebook_reel_deduplicates_by_shortcode() -> None:
    connection = connect(":memory:", load_vector_extension=False)
    connection.execute(
        "INSERT INTO reels(shortcode, url) VALUES (?, ?)",
        ("fb_333", "https://www.facebook.com/reel/333/"),
    )
    connection.commit()
    message = FakeMessage(connection, "https://www.facebook.com/watch/?v=333")

    await capture_message(
        SimpleNamespace(message=message),
        make_context(connection),
    )

    assert connection.execute("SELECT COUNT(*) FROM reels").fetchone()[0] == 1
    assert connection.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == 0
    assert message.replies == ["1 already saved."]
    assert message.count_at_reply == [(1, 0)]


@pytest.mark.asyncio
async def test_unresolved_facebook_share_link_falls_back_to_search() -> None:
    connection = connect(":memory:", load_vector_extension=False)

    def failing_resolver(_: str) -> str:
        raise TimeoutError("offline")

    message = FakeMessage(connection, "https://www.facebook.com/share/r/BROKEN/")
    context = SimpleNamespace(
        bot_data={"db": connection, "share_resolver": failing_resolver}
    )

    await capture_message(SimpleNamespace(message=message), context)

    assert message.count_at_reply == [(0, 0)]
    assert "Nothing matched" in message.replies[0]
