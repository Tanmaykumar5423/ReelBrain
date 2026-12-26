from __future__ import annotations

import sqlite3
import threading
from datetime import UTC, datetime

import pytest

from reelbrain.db.connection import connect
from reelbrain.db.jobs import JobsRepository
from reelbrain.db.kv import KVRepository
from reelbrain.db.reels import DuplicateReel, ReelsRepository
from reelbrain.db.reminders import RemindersRepository

NOW = datetime(2026, 11, 1, 10, tzinfo=UTC)


def clock() -> datetime:
    return NOW


@pytest.fixture
def database() -> sqlite3.Connection:
    connection = connect(":memory:")
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def add_reel(connection: sqlite3.Connection, shortcode: str = "ABC123") -> int:
    return ReelsRepository(connection).insert(
        shortcode,
        f"https://www.instagram.com/reel/{shortcode}/",
        title="Initial title",
    )


def test_reel_crud_lists_and_category_override(database) -> None:
    repository = ReelsRepository(database)
    reel_id = add_reel(database)
    assert repository.get_by_id(reel_id)["shortcode"] == "ABC123"
    assert repository.get_by_shortcode("ABC123")["id"] == reel_id
    with pytest.raises(DuplicateReel):
        add_reel(database)

    repository.update_fields(reel_id, {"title": "Updated title"})
    repository.set_category(reel_id, "career")
    repository.update_enrichment(reel_id, {"category": "ai", "summary": "Summary"})
    row = repository.get_by_id(reel_id)
    assert row["title"] == "Updated title"
    assert row["category"] == "career"
    assert row["category_overridden"] == 1
    assert repository.list_by_category("career")[0]["id"] == reel_id

    repository.set_status(reel_id, "seen")
    assert repository.list_unseen() == []
    repository.set_status(reel_id, "new")
    assert repository.list_recent()[0]["id"] == reel_id


def test_reel_delete_cascades_related_records(database) -> None:
    reel_id = add_reel(database)
    database.execute("INSERT INTO jobs(reel_id) VALUES (?)", (reel_id,))
    database.execute(
        "INSERT INTO reminders(reel_id, kind, remind_at) VALUES (?, ?, ?)",
        (reel_id, "deadline", "2026-11-02T09:00:00Z"),
    )
    database.commit()
    ReelsRepository(database).delete(reel_id)
    assert database.execute("SELECT count(*) FROM jobs").fetchone()[0] == 0
    assert database.execute("SELECT count(*) FROM reminders").fetchone()[0] == 0


def test_job_claim_order_future_filter_and_completion(database) -> None:
    reel_id = add_reel(database)
    jobs = JobsRepository(database, clock=clock, random_source=lambda: 0.5)
    jobs.enqueue(reel_id, priority=0)
    future_id = jobs.enqueue(reel_id, priority=100, next_run_at="2026-12-01T00:00:00Z")
    first_id = jobs.enqueue(reel_id, priority=10)

    claimed = jobs.claim()
    assert claimed["id"] == first_id
    assert claimed["attempts"] == 1
    assert jobs.claim()["priority"] == 0
    jobs.mark_done(first_id)
    assert (
        database.execute(
            "SELECT status FROM jobs WHERE id = ?", (first_id,)
        ).fetchone()[0]
        == "done"
    )
    assert (
        database.execute(
            "SELECT status FROM jobs WHERE id = ?", (future_id,)
        ).fetchone()[0]
        == "queued"
    )


def test_job_reschedule_backoff_failure_and_stale_recovery(database) -> None:
    reel_id = add_reel(database)
    jobs = JobsRepository(database, clock=clock, random_source=lambda: 0.5)
    job_id = jobs.enqueue(reel_id)
    jobs.reschedule(job_id, attempts=2, base_seconds=10, max_seconds=15, error="retry")
    row = database.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
    assert row["status"] == "queued"
    assert row["next_run_at"] == "2026-11-01T10:00:15Z"
    jobs.mark_failed(job_id, "permanent")
    assert (
        database.execute(
            "SELECT last_error FROM jobs WHERE id = ?", (job_id,)
        ).fetchone()[0]
        == "permanent"
    )

    stale_id = jobs.enqueue(reel_id)
    database.execute(
        "UPDATE jobs SET status='running', started_at=? WHERE id=?",
        ("2026-11-01T09:00:00Z", stale_id),
    )
    database.commit()
    assert jobs.recover_stale(900) == 1
    assert (
        database.execute("SELECT status FROM jobs WHERE id=?", (stale_id,)).fetchone()[
            0
        ]
        == "queued"
    )


def test_concurrent_claimers_only_claim_one_job(tmp_path) -> None:
    path = tmp_path / "jobs.db"
    setup = connect(path)
    reel_id = add_reel(setup)
    JobsRepository(setup, clock=clock).enqueue(reel_id)
    first = connect(path)
    second = connect(path)
    claimed: list[int] = []
    errors: list[Exception] = []
    barrier = threading.Barrier(2)

    def claim(connection: sqlite3.Connection) -> None:
        try:
            barrier.wait()
            row = JobsRepository(connection, clock=clock).claim()
            if row:
                claimed.append(row["id"])
        except Exception as error:
            errors.append(error)

    threads = [
        threading.Thread(target=claim, args=(first,)),
        threading.Thread(target=claim, args=(second,)),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert errors == []
    assert claimed == [1]


def test_reminders_due_sent_cancel_and_snooze(database) -> None:
    reel_id = add_reel(database)
    reminders = RemindersRepository(database, clock=clock)
    reminder_id = reminders.create(reel_id, "deadline", "2026-11-01T09:00:00Z")
    assert reminders.due()[0]["id"] == reminder_id
    reminders.mark_sent(reminder_id)
    assert reminders.due() == []

    second_id = reminders.create(reel_id, "deadline", "2026-11-01T09:00:00Z")
    snooze_id = reminders.snooze(second_id)
    assert database.execute(
        "SELECT sent_at FROM reminders WHERE id=?", (second_id,)
    ).fetchone()[0]
    assert (
        database.execute(
            "SELECT remind_at FROM reminders WHERE id=?", (snooze_id,)
        ).fetchone()[0]
        == "2026-11-02T09:00:00Z"
    )
    reminders.cancel_for_reel(reel_id)
    assert reminders.due() == []


def test_kv_ttl_get_and_purge(database) -> None:
    current = [NOW]
    kv = KVRepository(database, clock=lambda: current[0])
    kv.set("session", "value", ttl_seconds=60)
    assert kv.get("session") == "value"
    current[0] = NOW.replace(minute=2)
    assert kv.get("session") is None
    kv.set("permanent", "value")
    assert kv.purge_expired() == 0
    assert kv.get("permanent") == "value"
