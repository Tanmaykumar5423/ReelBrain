from __future__ import annotations

from datetime import datetime

import pytest

from reelbrain.db.connection import connect
from reelbrain.scheduling.reminders import ReminderDispatcher


def database(remind_at: str, deadline: str = "2026-11-20"):
    connection = connect(":memory:", load_vector_extension=False)
    connection.execute(
        "INSERT INTO reels(id, shortcode, url, title, summary, deadline, status) "
        "VALUES (1, 'ONE', 'url', 'Deadline reel', 'Do the thing', ?, 'new')",
        (deadline,),
    )
    connection.execute(
        "INSERT INTO reminders(reel_id, kind, remind_at) VALUES (1, 'deadline', ?)",
        (remind_at,),
    )
    connection.commit()
    return connection


class FakeNotifier:
    def __init__(self):
        self.sent = []

    async def send(self, chat_id, text, **kwargs):
        self.sent.append((chat_id, text, kwargs))


def clock(value: str):
    current = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return lambda: current


@pytest.mark.asyncio
async def test_dispatch_sends_due_reminder_with_buttons_and_late_marker():
    connection = database("2026-11-20T08:00:00Z")
    notifier = FakeNotifier()
    dispatcher = ReminderDispatcher(
        connection,
        notifier=notifier,
        chat_id=42,
        clock=clock("2026-11-20T10:00:00Z"),
        late_grace_minutes=60,
    )

    sent = await dispatcher.dispatch()

    assert sent == 1
    assert notifier.sent[0][0] == 42
    assert notifier.sent[0][1].startswith("(late)")
    assert "Due today" in notifier.sent[0][1]
    buttons = notifier.sent[0][2]["reply_markup"]["inline_keyboard"]
    assert [button["callback_data"] for button in buttons[0]] == [
        "done:1",
        "snz:1",
        "open:1",
    ]
    assert (
        connection.execute("SELECT sent_at FROM reminders WHERE id=1").fetchone()[0]
        is not None
    )


@pytest.mark.asyncio
async def test_dispatch_is_idempotent_and_exactly_on_time_is_not_late():
    connection = database("2026-11-25T10:00:00Z", deadline="2026-11-25")
    notifier = FakeNotifier()
    dispatcher = ReminderDispatcher(
        connection,
        notifier=notifier,
        chat_id=42,
        clock=clock("2026-11-25T10:00:00Z"),
    )

    assert await dispatcher.dispatch() == 1
    assert await dispatcher.dispatch() == 0
    assert not notifier.sent[0][1].startswith("(late)")


@pytest.mark.asyncio
async def test_dispatch_claim_prevents_second_dispatcher_duplicate():
    connection = database("2026-11-25T10:00:00Z")
    first = FakeNotifier()
    second = FakeNotifier()
    dispatcher = ReminderDispatcher(
        connection,
        notifier=first,
        chat_id=42,
        clock=clock("2026-11-25T10:00:00Z"),
    )
    other = ReminderDispatcher(
        connection,
        notifier=second,
        chat_id=42,
        clock=clock("2026-11-25T10:00:00Z"),
    )

    assert await dispatcher.dispatch() == 1
    assert await other.dispatch() == 0
