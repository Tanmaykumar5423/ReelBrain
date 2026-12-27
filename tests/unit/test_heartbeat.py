from __future__ import annotations

import sqlite3
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from reelbrain.bot.schedule import register_scheduled_jobs
from reelbrain.db.connection import connect
from reelbrain.heartbeat import (
    format_heartbeat_status,
    heartbeat_alert_if_needed,
    heartbeat_status,
    record_heartbeat,
)
from reelbrain.worker.main import Worker


def test_heartbeat_status_and_alert_deduplication() -> None:
    connection = connect(":memory:", load_vector_extension=False)
    now = datetime(2026, 12, 27, 12, 0, tzinfo=UTC)

    missing = heartbeat_status(connection, now=now, alert_after_s=300)
    assert missing.present is False
    assert missing.stale is True
    assert "no heartbeat yet" in format_heartbeat_status(missing)
    first_alert = heartbeat_alert_if_needed(connection, now=now, alert_after_s=300)
    assert "heartbeat missing" in first_alert
    assert heartbeat_alert_if_needed(connection, now=now, alert_after_s=300) is None

    record_heartbeat(connection, now=now, pid=42)
    fresh = heartbeat_status(
        connection, now=now + timedelta(seconds=30), alert_after_s=300
    )
    assert fresh.present and not fresh.stale
    assert fresh.pid == 42
    assert "online" in format_heartbeat_status(fresh)
    assert (
        heartbeat_alert_if_needed(
            connection, now=now + timedelta(seconds=30), alert_after_s=300
        )
        is None
    )

    stale_at = now + timedelta(seconds=600)
    stale = heartbeat_status(connection, now=stale_at, alert_after_s=300)
    assert stale.stale
    assert "offline" in format_heartbeat_status(stale)
    stale_alert = heartbeat_alert_if_needed(connection, now=stale_at, alert_after_s=300)
    assert "heartbeat stale" in stale_alert
    assert "Check the worker process" in stale_alert
    assert (
        heartbeat_alert_if_needed(connection, now=stale_at, alert_after_s=300) is None
    )


def test_worker_records_heartbeat_respecting_interval() -> None:
    connection = connect(":memory:", load_vector_extension=False)
    calls: list[float] = []
    clock_values = iter([0.0, 10.0, 61.0])

    worker = Worker(
        connection,
        sleeper=lambda _: None,
        heartbeat=lambda: calls.append(1),
        heartbeat_interval_s=60,
        monotonic=lambda: next(clock_values),
    )
    assert worker.run_once() is False
    assert calls == [1]
    assert worker.run_once() is False
    assert calls == [1]
    assert worker.run_once() is False
    assert calls == [1, 1]


@pytest.mark.asyncio
async def test_schedule_registers_heartbeat_watch_and_sends_once() -> None:
    class FakeQueue:
        def __init__(self) -> None:
            self.repeating: list[tuple] = []
            self.daily: list[tuple] = []

        def run_repeating(self, callback, **kwargs):
            self.repeating.append((callback, kwargs))

        def run_daily(self, callback, **kwargs):
            self.daily.append((callback, kwargs))

    class FakeBot:
        def __init__(self) -> None:
            self.sent: list[dict] = []

        async def send_message(self, **kwargs):
            self.sent.append(kwargs)

    connection = connect(":memory:", load_vector_extension=False)
    queue = FakeQueue()
    bot = FakeBot()
    app = SimpleNamespace(job_queue=queue, bot=bot, bot_data={"db": connection})
    settings = SimpleNamespace(
        allowed_telegram_user_id=7,
        app=SimpleNamespace(timezone="Asia/Kolkata"),
        reminders=SimpleNamespace(poll_interval_s=60, late_grace_minutes=60),
        digest=SimpleNamespace(weekday="sun", hour_local=19, unseen_after_days=7),
        worker=SimpleNamespace(heartbeat_alert_after_s=300),
    )

    register_scheduled_jobs(app, settings)

    names = [kwargs["name"] for _, kwargs in queue.repeating]
    assert names[0] == "reminder-dispatch"
    assert "worker-heartbeat" in names
    callback = next(
        callback
        for callback, kwargs in queue.repeating
        if kwargs["name"] == "worker-heartbeat"
    )
    context = SimpleNamespace(application=app)
    await callback(context)
    await callback(context)
    assert len(bot.sent) == 1
    assert "heartbeat" in bot.sent[0]["text"].lower()
    assert bot.sent[0]["chat_id"] == 7


def test_heartbeat_ignores_corrupt_payloads() -> None:
    connection: sqlite3.Connection = connect(":memory:", load_vector_extension=False)
    connection.execute(
        "INSERT INTO kv(key, value) VALUES ('worker:heartbeat', 'not-json')"
    )
    connection.commit()
    status = heartbeat_status(connection, now=datetime.now(UTC))
    assert status.present is False
    assert status.stale is True
