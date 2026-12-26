from __future__ import annotations

from datetime import datetime

import pytest

from reelbrain.db.connection import connect
from reelbrain.scheduling.reminders import ReminderScheduler
from reelbrain.scheduling.timing import TimingFlow


def database():
    connection = connect(":memory:", load_vector_extension=False)
    connection.execute(
        "INSERT INTO reels(id, shortcode, url, title, time_sensitive, "
        "deadline_confidence) "
        "VALUES (1, 'ONE', 'url', 'Time-sensitive reel', 1, 'low')"
    )
    connection.commit()
    return connection


def clock():
    return lambda: datetime.fromisoformat("2026-11-01T10:00:00+00:00")


@pytest.mark.asyncio
async def test_timing_question_is_sent_once_with_answer_buttons():
    connection = database()
    sent = []

    async def send(text, **kwargs):
        sent.append((text, kwargs))

    flow = TimingFlow(
        connection, scheduler=ReminderScheduler(connection, clock=clock())
    )

    assert await flow.ask_if_needed(1, send) is True
    assert await flow.ask_if_needed(1, send) is False
    assert len(sent) == 1
    callbacks = [
        button["callback_data"]
        for row in sent[0][1]["reply_markup"]["inline_keyboard"]
        for button in row
    ]
    assert callbacks == ["tim:1:week", "tim:1:month", "tim:1:none", "tim:1:diff"]


def test_timing_answers_create_soft_reminder_or_clear_sensitivity():
    connection = database()
    flow = TimingFlow(
        connection, scheduler=ReminderScheduler(connection, clock=clock())
    )

    assert flow.answer(1, "week") is not None
    assert (
        connection.execute("SELECT kind FROM reminders WHERE cancelled=0").fetchone()[0]
        == "soft"
    )

    connection.execute("DELETE FROM reminders")
    connection.execute("UPDATE reels SET timing_asked=0 WHERE id=1")
    connection.commit()
    assert flow.answer(1, "none") is None
    assert (
        connection.execute("SELECT time_sensitive FROM reels WHERE id=1").fetchone()[0]
        == 0
    )


def test_different_date_stores_pending_and_accepts_typed_date():
    connection = database()
    flow = TimingFlow(
        connection, scheduler=ReminderScheduler(connection, clock=clock())
    )

    flow.begin_different_date(1)
    assert flow.pending_reel_id() == 1
    assert flow.accept_date(1, "2026-11-20") is True
    row = connection.execute(
        "SELECT deadline, deadline_confidence, time_sensitive FROM reels WHERE id=1"
    ).fetchone()
    assert tuple(row) == ("2026-11-20", "high", 1)


def test_invalid_typed_dates_keep_pending_prompt():
    connection = database()
    flow = TimingFlow(
        connection, scheduler=ReminderScheduler(connection, clock=clock())
    )
    flow.begin_different_date(1)

    assert flow.accept_date(1, "2026-10-31") is False
    assert flow.pending_reel_id() == 1
    assert flow.accept_date(1, "2028-01-01") is False
    assert flow.pending_reel_id() == 1
    assert flow.accept_date(999, "2026-11-20") is False
