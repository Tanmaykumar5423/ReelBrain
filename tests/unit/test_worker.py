from __future__ import annotations

import sqlite3
from datetime import UTC, datetime

import pytest

from reelbrain.db.connection import connect
from reelbrain.db.jobs import JobsRepository
from reelbrain.db.reels import ReelsRepository
from reelbrain.search.embed import embedding_text
from reelbrain.worker.extract import MediaResult
from reelbrain.worker.main import Worker
from reelbrain.worker.pipeline import (
    RetryableError,
    make_index_step,
    run_pipeline,
)

NOW = datetime(2026, 11, 1, 10, tzinfo=UTC)


def clock() -> datetime:
    return NOW


def database() -> sqlite3.Connection:
    return connect(":memory:")


def add_reel(connection: sqlite3.Connection, shortcode: str = "ABC") -> int:
    return ReelsRepository(connection).insert(
        shortcode, f"https://www.instagram.com/reel/{shortcode}/"
    )


def test_pipeline_persists_transcript_and_source_language_from_media():
    connection = database()
    reel_id = add_reel(connection)
    result = MediaResult(True, True, 2, "overlay", "hello world", "en")
    run_pipeline(connection, reel_id, media=lambda _row: result)
    row = ReelsRepository(connection).get_by_id(reel_id)
    assert row["transcript"] == "hello world"
    assert row["source_language"] == "en"
    assert row["frame_text"] == "overlay"


def test_pipeline_normalizes_enrichment_source_language() -> None:
    connection = database()
    reel_id = add_reel(connection)
    run_pipeline(
        connection,
        reel_id,
        media=lambda _row: MediaResult(
            False, False, 0, transcript="hello", source_language="en"
        ),
        enrich=lambda _row: {
            "title": "Hindi title",
            "source_language": "Hindi",
        },
    )
    row = ReelsRepository(connection).get_by_id(reel_id)
    assert row["source_language"] == "hi"

    run_pipeline(
        connection,
        reel_id,
        media=lambda _row: MediaResult(False, False, 0),
        enrich=lambda _row: {
            "title": "Hindi title",
            "source_language": "",
        },
    )
    assert ReelsRepository(connection).get_by_id(reel_id)["source_language"] == "hi"


def test_pipeline_persists_metadata_before_media_failure() -> None:
    connection = database()
    reel_id = add_reel(connection)

    def metadata(_row):
        return {"author": "alice", "caption": "A useful caption"}

    def media(_row):
        raise RetryableError("download failed")

    try:
        run_pipeline(
            connection,
            reel_id,
            metadata=metadata,
            media=media,
        )
    except RetryableError:
        pass

    row = ReelsRepository(connection).get_by_id(reel_id)
    assert row["author"] == "alice"
    assert row["caption"] == "A useful caption"
    assert row["processing_state"] == "partial"


def test_pipeline_enriches_available_caption_after_media_and_ocr_failures() -> None:
    connection = database()
    reel_id = add_reel(connection)
    ReelsRepository(connection).update_fields(reel_id, {"caption": "caption"})
    enriched: list[str] = []

    def fail(_row):
        raise RuntimeError("temporary")

    run = None
    try:
        run = run_pipeline(
            connection,
            reel_id,
            media=fail,
            transcribe=fail,
            ocr=fail,
            enrich=lambda row: enriched.append(row["caption"]) or {"title": "Title"},
        )
    except RetryableError:
        pass

    assert run is None
    assert enriched == ["caption"]
    assert ReelsRepository(connection).get_by_id(reel_id)["title"] == "Title"


def test_pipeline_indexes_and_sends_enriched_card() -> None:
    connection = database()
    reel_id = add_reel(connection)
    ReelsRepository(connection).update_fields(reel_id, {"caption": "caption"})
    indexed: list[str] = []
    cards: list[str] = []

    run_pipeline(
        connection,
        reel_id,
        enrich=lambda _row: {
            "title": "Useful title",
            "summary": "Useful summary",
            "category": "ai",
            "tags": ["ai"],
        },
        index=lambda row: indexed.append(row["title"]),
        card=lambda row: cards.append(row["title"]),
    )

    assert indexed == ["Useful title"]
    assert cards == ["Useful title"]
    row = ReelsRepository(connection).get_by_id(reel_id)
    assert row["processing_state"] == "complete"
    assert row["processed_at"] is not None and row["processed_at"].endswith("Z")


def test_pipeline_persists_media_ocr_text_before_enrichment() -> None:
    connection = database()
    reel_id = add_reel(connection, "OVERLAY")
    reels = ReelsRepository(connection)
    reels.update_fields(reel_id, {"caption": None})
    observed: list[str] = []

    run_pipeline(
        connection,
        reel_id,
        media=lambda _row: MediaResult(
            has_video=True,
            audio_created=False,
            frame_count=1,
            frame_text="Apply by November 12",
        ),
        enrich=lambda row: observed.append(row["frame_text"]) or {"title": "Deadline"},
    )

    assert observed == ["Apply by November 12"]
    assert reels.get_by_id(reel_id)["frame_text"] == "Apply by November 12"


def test_pipeline_metadata_failure_keeps_successful_enrichment_without_retry() -> None:
    connection = database()
    reel_id = add_reel(connection)
    indexed: list[str] = []
    cards: list[str] = []

    def metadata(_row):
        raise RuntimeError("yt-dlp metadata blocked")

    result = run_pipeline(
        connection,
        reel_id,
        metadata=metadata,
        media=lambda _row: MediaResult(True, True, 1, "overlay", "transcript", "en"),
        enrich=lambda _row: {
            "title": "Recovered title",
            "summary": "Recovered summary",
            "category": "productivity",
            "tags": ["focus"],
        },
        index=lambda row: indexed.append(row["title"]),
        card=lambda row: cards.append(row["title"]),
    )

    row = ReelsRepository(connection).get_by_id(reel_id)
    assert result.state == "partial"
    assert row["processing_state"] == "partial"
    assert row["title"] == "Recovered title"
    assert indexed == ["Recovered title"]
    assert cards == ["Recovered title"]


def test_pipeline_without_text_saves_partial_fallback_and_retries() -> None:
    connection = database()
    reel_id = add_reel(connection)
    with pytest.raises(RetryableError, match="no usable text"):
        run_pipeline(connection, reel_id, enrich=lambda _row: {})
    row = ReelsRepository(connection).get_by_id(reel_id)
    assert row["title"] == "Untitled reel"
    assert row["processing_state"] == "partial"


def test_index_step_reads_sqlite_row_and_upserts_vector() -> None:
    connection = database()
    reel_id = add_reel(connection)
    ReelsRepository(connection).update_fields(
        reel_id,
        {
            "title": "Useful title",
            "summary": "Useful summary",
            "category": "ai",
            "tags": '["ai"]',
            "transcript": "hello",
        },
    )

    class FakeEmbedder:
        def __init__(self) -> None:
            self.texts: list[str] = []

        def embed(self, record, *, category_label=None):
            self.texts.append(embedding_text(record, category_label=category_label))
            return [0.5, 0.25]

    class FakeBackend:
        def __init__(self) -> None:
            self.rows: list[tuple[int, list[float]]] = []

        def upsert(self, row_id: int, vector: list[float]) -> None:
            self.rows.append((row_id, vector))

    embedder = FakeEmbedder()
    backend = FakeBackend()
    index = make_index_step(embedder, backend, {"ai": "AI and ML"})
    team = ReelsRepository(connection).get_by_id(reel_id)
    index(team)

    assert backend.rows == [(reel_id, [0.5, 0.25])]
    assert embedder.texts and "Category: AI and ML." in embedder.texts[0]


def test_worker_retries_then_marks_failed_and_notifies_once() -> None:
    connection = database()
    reel_id = add_reel(connection)
    jobs = JobsRepository(connection, clock=clock, random_source=lambda: 0.5)
    job_id = jobs.enqueue(reel_id)
    notifications: list[str] = []

    worker = Worker(
        connection,
        jobs=jobs,
        clock=clock,
        max_attempts=2,
        notify=lambda _job, error: notifications.append(error),
        pipeline=lambda _job: (_ for _ in ()).throw(RetryableError("nope")),
    )
    assert worker.run_once() is True
    assert (
        connection.execute("SELECT status FROM jobs WHERE id=?", (job_id,)).fetchone()[
            0
        ]
        == "queued"
    )
    connection.execute(
        "UPDATE jobs SET next_run_at=? WHERE id=?", (NOW.isoformat(), job_id)
    )
    connection.commit()
    assert worker.run_once() is True
    row = connection.execute(
        "SELECT status, notified FROM jobs WHERE id=?", (job_id,)
    ).fetchone()
    assert (row["status"], row["notified"]) == ("failed", 1)
    assert notifications == ["nope"]


def test_worker_throttles_import_jobs_only() -> None:
    connection = database()
    import_id = JobsRepository(connection, clock=clock).enqueue(
        add_reel(connection, "IMPORT"), priority=0
    )
    live_id = JobsRepository(connection, clock=clock).enqueue(
        add_reel(connection, "LIVE"), priority=10
    )
    sleeps: list[float] = []
    jobs = JobsRepository(connection, clock=clock)
    worker = Worker(
        connection,
        jobs=jobs,
        clock=clock,
        import_min_interval_s=7,
        sleeper=sleeps.append,
        pipeline=lambda _job: None,
    )
    worker.run_once()
    worker.run_once()
    assert sleeps == [7]
    assert {import_id, live_id} == {
        row["id"]
        for row in connection.execute("SELECT id FROM jobs WHERE status='done'")
    }


def test_worker_recovers_stale_jobs_and_live_priority_wins() -> None:
    connection = database()
    import_reel = add_reel(connection, "IMPORT")
    live_reel = add_reel(connection, "LIVE")
    jobs = JobsRepository(connection, clock=clock)
    import_id = jobs.enqueue(import_reel, priority=0)
    live_id = jobs.enqueue(live_reel, priority=10)
    connection.execute(
        "UPDATE jobs SET status='running', started_at=? WHERE id=?",
        ("2026-11-01T08:00:00Z", import_id),
    )
    connection.commit()
    seen: list[int] = []
    worker = Worker(
        connection,
        jobs=jobs,
        clock=clock,
        stale_running_after_s=900,
        pipeline=lambda job: seen.append(job["id"]),
    )
    assert worker.run_once() is True
    assert seen == [live_id]
    assert (
        connection.execute(
            "SELECT status FROM jobs WHERE id=?", (import_id,)
        ).fetchone()["status"]
        == "queued"
    )
