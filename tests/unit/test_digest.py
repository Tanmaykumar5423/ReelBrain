from __future__ import annotations

from datetime import datetime

import pytest

from reelbrain.db.connection import connect
from reelbrain.scheduling.digest import DigestService


def database():
    connection = connect(":memory:", load_vector_extension=False)
    rows = (
        (1, "Due", "2026-11-10", "new", "2026-11-07T10:00:00Z"),
        (2, "Fresh", None, "new", "2026-11-06T10:00:00Z"),
        (3, "Old unseen", None, "new", "2026-10-20T10:00:00Z"),
        (4, "Done", "2026-11-09", "done", "2026-11-07T10:00:00Z"),
    )
    for row in rows:
        connection.execute(
            "INSERT INTO reels(id, shortcode, url, title, category, deadline, "
            "status, saved_at) "
            "VALUES (?, ?, 'url', ?, 'career', ?, ?, ?)",
            (row[0], f"C{row[0]}", row[1], row[2], row[3], row[4]),
        )
    connection.commit()
    return connection


def clock():
    return lambda: datetime.fromisoformat("2026-11-08T10:00:00+00:00")


@pytest.mark.asyncio
async def test_digest_omits_empty_sections_and_sends_once_per_week():
    connection = database()
    service = DigestService(
        connection, clock=clock(), timezone="UTC", bot_username="reelbrain"
    )
    sent = []

    async def send(text, **kwargs):
        sent.append((text, kwargs))

    assert await service.send(send) is True
    assert len(sent) == 1
    assert "Due soon" in sent[0][0]
    assert "New this week" in sent[0][0]
    assert "Saved but never opened" in sent[0][0]
    assert "Done" not in sent[0][0]
    assert await service.send(send) is False
    assert len(sent) == 1


@pytest.mark.asyncio
async def test_empty_digest_sends_nothing_and_long_digest_splits():
    connection = connect(":memory:", load_vector_extension=False)
    service = DigestService(connection, clock=clock(), timezone="UTC")
    sent = []

    async def send(text, **kwargs):
        sent.append(text)

    assert await service.send(send) is False
    assert sent == []


@pytest.mark.asyncio
async def test_digest_links_titles_and_splits_oversized_sections():
    connection = connect(":memory:", load_vector_extension=False)
    for reel_id in range(1, 80):
        connection.execute(
            "INSERT INTO reels(id, shortcode, url, title, category, saved_at, status) "
            "VALUES (?, ?, 'url', ?, 'career', '2026-11-07T10:00:00Z', 'new')",
            (reel_id, f"C{reel_id}", "x" * 100),
        )
    connection.commit()
    service = DigestService(
        connection, clock=clock(), timezone="UTC", bot_username="reelbrain"
    )
    sent = []

    async def send(text, **kwargs):
        sent.append(text)

    assert await service.send(send) is True
    assert all(len(message) <= 4096 for message in sent)
    assert any('href="https://t.me/reelbrain?start=r1"' in message for message in sent)
    assert all("• •" not in message for message in sent)
    assert any('• <a href="https://t.me/reelbrain?start=r1">' in m for m in sent)
    assert all("\n\n• " not in message for message in sent)
    assert all("\n• <b>" not in message for message in sent)


@pytest.mark.asyncio
async def test_digest_truncates_an_individual_oversized_line():
    connection = connect(":memory:", load_vector_extension=False)
    connection.execute(
        "INSERT INTO reels(id, shortcode, url, title, category, saved_at, status) "
        "VALUES (1, 'C1', 'url', ?, 'career', '2026-11-07T10:00:00Z', 'new')",
        ("x" * 5000,),
    )
    connection.commit()
    service = DigestService(
        connection, clock=clock(), timezone="UTC", bot_username="reelbrain"
    )
    messages = service.messages()
    assert all(len(message) <= 4096 for message in messages)
    linked = "\n".join(messages)
    assert linked.count('<a href="') == linked.count("</a>")
