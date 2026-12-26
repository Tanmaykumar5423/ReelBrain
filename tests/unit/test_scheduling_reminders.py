from __future__ import annotations

from datetime import datetime

from reelbrain.db.connection import connect
from reelbrain.scheduling.reminders import ReminderScheduler


def database(status="new", deadline="2026-11-20", confidence="high"):
    connection = connect(":memory:", load_vector_extension=False)
    connection.execute(
        "INSERT INTO reels(id, shortcode, url, status, deadline, deadline_confidence) "
        "VALUES (1, 'ONE', 'url', ?, ?, ?)",
        (status, deadline, confidence),
    )
    connection.commit()
    return connection


def clock(value: str):
    current = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return lambda: current


def local_times(connection):
    return [
        row["remind_at"]
        for row in connection.execute(
            "SELECT remind_at FROM reminders WHERE cancelled=0 ORDER BY remind_at"
        )
    ]


def test_deadline_slots_use_strict_future_boundary_and_ist_conversion():
    connection = database()
    scheduler = ReminderScheduler(
        connection,
        clock=clock("2026-11-01T04:30:00Z"),
        timezone="Asia/Kolkata",
        offsets_days=(3, 1, 0),
        hour_local=9,
    )

    scheduler.sync_deadline(1)

    assert local_times(connection) == [
        "2026-11-17T03:30:00Z",
        "2026-11-19T03:30:00Z",
        "2026-11-20T03:30:00Z",
    ]


def test_past_slots_status_and_low_confidence_are_skipped():
    connection = database(deadline="2026-11-20")
    scheduler = ReminderScheduler(
        connection,
        clock=clock("2026-11-20T06:30:00Z"),
        timezone="Asia/Kolkata",
    )
    scheduler.sync_deadline(1)
    assert local_times(connection) == []

    connection = database(status="done")
    scheduler = ReminderScheduler(connection, clock=clock("2026-11-01T00:00:00Z"))
    scheduler.sync_deadline(1)
    assert local_times(connection) == []

    connection = database(confidence="low")
    scheduler = ReminderScheduler(connection, clock=clock("2026-11-01T00:00:00Z"))
    scheduler.sync_deadline(1)
    assert local_times(connection) == []


def test_deadline_change_cancels_unsent_and_recreates_slots():
    connection = database()
    scheduler = ReminderScheduler(connection, clock=clock("2026-11-01T00:00:00Z"))
    scheduler.sync_deadline(1)
    connection.execute("UPDATE reels SET deadline='2026-11-25' WHERE id=1")
    connection.commit()
    scheduler.sync_deadline(1)

    active = connection.execute(
        "SELECT remind_at FROM reminders WHERE cancelled=0 ORDER BY remind_at"
    ).fetchall()
    assert [row[0] for row in active] == [
        "2026-11-22T03:30:00Z",
        "2026-11-24T03:30:00Z",
        "2026-11-25T03:30:00Z",
    ]
    assert (
        connection.execute(
            "SELECT COUNT(*) FROM reminders WHERE cancelled=1"
        ).fetchone()[0]
        == 3
    )


def test_soft_answers_and_no_date():
    connection = database(deadline=None, confidence=None)
    scheduler = ReminderScheduler(connection, clock=clock("2026-11-01T00:00:00Z"))
    scheduler.create_soft(1, "This week")
    assert local_times(connection) == ["2026-11-04T03:30:00Z"]

    scheduler.create_soft(1, "This month")
    assert local_times(connection)[-1] == "2026-11-15T03:30:00Z"
    scheduler.create_soft(1, "No date")
    assert (
        connection.execute(
            "SELECT COUNT(*) FROM reminders WHERE cancelled=0"
        ).fetchone()[0]
        == 0
    )


def test_done_cancels_soft_and_snooze_reminders():
    connection = database(deadline=None, confidence=None)
    scheduler = ReminderScheduler(connection, clock=clock("2026-11-01T00:00:00Z"))
    scheduler.create_soft(1, "week")
    connection.execute(
        "INSERT INTO reminders(reel_id, kind, remind_at) VALUES (1, 'snooze', ?)",
        ("2026-11-02T03:30:00Z",),
    )
    connection.execute("UPDATE reels SET status='done' WHERE id=1")
    connection.commit()
    scheduler.sync_deadline(1)

    assert (
        connection.execute(
            "SELECT COUNT(*) FROM reminders WHERE cancelled=0"
        ).fetchone()[0]
        == 0
    )


def test_snooze_uses_next_local_morning_and_timing_question_is_one_shot():
    connection = database(deadline=None, confidence=None)
    scheduler = ReminderScheduler(connection, clock=clock("2026-11-01T10:00:00Z"))
    reminder_id = scheduler.create_soft(1, "week")
    assert reminder_id is not None
    connection.execute("UPDATE reminders SET sent_at=NULL WHERE id=?", (reminder_id,))
    connection.commit()

    snoozed_id = scheduler.snooze(reminder_id)
    assert (
        connection.execute(
            "SELECT remind_at FROM reminders WHERE id=?", (snoozed_id,)
        ).fetchone()[0]
        == "2026-11-02T03:30:00Z"
    )
    second_connection = database(deadline=None, confidence=None)
    second_scheduler = ReminderScheduler(second_connection)
    assert second_scheduler.mark_timing_asked(1) is True
    assert second_scheduler.mark_timing_asked(1) is False
