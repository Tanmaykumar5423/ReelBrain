from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from reelbrain.bot.callbacks import handle_callback
from reelbrain.db.connection import connect


class FakeQuery:
    def __init__(self, data: str) -> None:
        self.data = data
        self.answers: list[str] = []
        self.edits: list[str] = []

    async def answer(self, text: str = "") -> None:
        self.answers.append(text)

    async def edit_message_text(self, text: str, **kwargs) -> None:
        self.edits.append(text)


def _context(connection):
    return SimpleNamespace(bot_data={"db": connection})


def _seed(connection) -> None:
    connection.execute(
        "INSERT INTO reels(id, shortcode, url, title, status) "
        "VALUES (1, 'ONE', 'https://instagram.com/reel/ONE/', 'One', 'new')"
    )
    connection.execute(
        "INSERT INTO reminders(reel_id, kind, remind_at) VALUES (1, 'deadline', ?)",
        ((datetime.now(UTC) + timedelta(days=1)).isoformat(),),
    )
    connection.commit()


@pytest.mark.asyncio
async def test_set_category_persists_override_and_renders_card() -> None:
    connection = connect(":memory:", load_vector_extension=False)
    _seed(connection)
    query = FakeQuery("set:1:career")

    await handle_callback(SimpleNamespace(callback_query=query), _context(connection))

    row = connection.execute(
        "SELECT category, category_overridden FROM reels WHERE id = 1"
    ).fetchone()
    assert tuple(row) == ("career", 1)
    assert query.answers == [""]
    assert "One" in query.edits[0]


@pytest.mark.asyncio
async def test_done_status_cancels_unsent_reminders() -> None:
    connection = connect(":memory:", load_vector_extension=False)
    _seed(connection)
    query = FakeQuery("st:1:done")

    await handle_callback(SimpleNamespace(callback_query=query), _context(connection))

    assert (
        connection.execute("SELECT status FROM reels WHERE id = 1").fetchone()[0]
        == "done"
    )
    assert (
        connection.execute(
            "SELECT cancelled FROM reminders WHERE reel_id = 1"
        ).fetchone()[0]
        == 1
    )


@pytest.mark.asyncio
async def test_stale_and_unknown_callbacks_answer_toast_without_crashing() -> None:
    connection = connect(":memory:", load_vector_extension=False)

    for data in ("open:99", "wat:1"):
        query = FakeQuery(data)
        await handle_callback(
            SimpleNamespace(callback_query=query), _context(connection)
        )
        assert query.answers == ["That's no longer available"]


@pytest.mark.asyncio
async def test_open_marks_new_reel_seen() -> None:
    connection = connect(":memory:", load_vector_extension=False)
    _seed(connection)
    query = FakeQuery("open:1")

    await handle_callback(SimpleNamespace(callback_query=query), _context(connection))

    assert (
        connection.execute("SELECT status FROM reels WHERE id = 1").fetchone()[0]
        == "seen"
    )


@pytest.mark.asyncio
async def test_non_allowed_callback_is_ignored() -> None:
    connection = connect(":memory:", load_vector_extension=False)
    _seed(connection)
    query = FakeQuery("open:1")
    update = SimpleNamespace(
        callback_query=query,
        effective_user=SimpleNamespace(id=99),
    )
    context = SimpleNamespace(bot_data={"db": connection, "allowed_user_id": 42})

    await handle_callback(update, context)

    assert query.answers == []
    assert (
        connection.execute("SELECT status FROM reels WHERE id = 1").fetchone()[0]
        == "new"
    )
