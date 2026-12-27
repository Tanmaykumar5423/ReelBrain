from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

import reelbrain.bot.handlers_admin as handlers_admin
from reelbrain.bot.handlers_admin import (
    handle_export,
    handle_status,
    handle_storage,
    handle_sync,
)
from reelbrain.db.connection import connect
from reelbrain.heartbeat import record_heartbeat


class Message:
    def __init__(self) -> None:
        self.replies: list[tuple[str, dict]] = []
        self.documents: list[tuple[dict, bytes]] = []

    async def reply_text(self, text, **kwargs):
        self.replies.append((text, kwargs))

    async def reply_document(self, **kwargs):
        self.documents.append((kwargs, Path(kwargs["document"]).read_bytes()))


def _connection():
    connection = connect(":memory:", load_vector_extension=False)
    connection.execute(
        "INSERT INTO reels(shortcode, url, title, category, saved_at) "
        "VALUES ('ABC', 'https://instagram.test/ABC', 'Study reel', 'career', "
        "'2026-12-27T00:00:00Z')"
    )
    connection.commit()
    return connection


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("fmt", "filename"),
    [
        ("json", "reelbrain-library.json"),
        ("csv", "reelbrain-library.csv"),
        ("ics", "reelbrain-deadlines.ics"),
        ("md", "reelbrain-vault.zip"),
        ("obsidian", "reelbrain-vault.zip"),
    ],
)
async def test_export_command_supports_richer_formats(fmt, filename) -> None:
    connection = _connection()
    message = Message()
    await handle_export(
        SimpleNamespace(message=message),
        SimpleNamespace(args=[fmt], bot_data={"db": connection}),
    )
    kwargs, payload = message.documents[0]
    assert kwargs["filename"] == filename
    assert payload
    if fmt == "json":
        assert json.loads(payload)["count"] == 1


@pytest.mark.asyncio
async def test_export_command_rejects_unknown_format_and_large_payload(
    monkeypatch,
) -> None:
    connection = _connection()
    message = Message()
    await handle_export(
        SimpleNamespace(message=message),
        SimpleNamespace(args=["pdf"], bot_data={"db": connection}),
    )
    assert "Usage: /export" in message.replies[0][0]

    monkeypatch.setattr(handlers_admin, "MAX_EXPORT_BYTES", 1)
    message = Message()
    await handle_export(
        SimpleNamespace(message=message),
        SimpleNamespace(args=["json"], bot_data={"db": connection}),
    )
    assert "over 50 MB" in message.replies[0][0]
    assert not message.documents


@pytest.mark.asyncio
async def test_storage_command_reports_data_folder(tmp_path) -> None:
    (tmp_path / "downloads").mkdir()
    (tmp_path / "downloads" / "ONE.mp4").write_bytes(b"1234")
    message = Message()
    await handle_storage(
        SimpleNamespace(message=message),
        SimpleNamespace(bot_data={"data_dir": tmp_path}),
    )
    text, kwargs = message.replies[0]
    assert "Storage usage" in text
    assert "Videos: 1" in text
    assert str(tmp_path) in text
    assert kwargs["parse_mode"] == "HTML"


@pytest.mark.asyncio
async def test_sync_command_reports_disabled_and_runs_full_sync() -> None:
    message = Message()
    await handle_sync(
        SimpleNamespace(message=message),
        SimpleNamespace(args=[], bot_data={}),
    )
    assert "not enabled" in message.replies[0][0]

    calls: list[bool] = []

    def fake_sync(*, full: bool):
        calls.append(full)
        return "Synced: 2 reels (inserted=2)"

    message = Message()
    await handle_sync(
        SimpleNamespace(message=message),
        SimpleNamespace(args=["full"], bot_data={"lightrag_sync": fake_sync}),
    )
    assert calls == [True]
    assert "Full LightRAG sync complete." in message.replies[0][0]
    assert "inserted=2" in message.replies[0][0]

    async def async_sync(*, full: bool):
        calls.append(full)
        return [SimpleNamespace(action="skipped")]

    message = Message()
    await handle_sync(
        SimpleNamespace(message=message),
        SimpleNamespace(args=[], bot_data={"lightrag_sync": async_sync}),
    )
    assert calls[-1] is False
    assert "skipped=1" in message.replies[0][0]


@pytest.mark.asyncio
async def test_sync_command_reports_failure_without_leaking_secrets() -> None:
    def failing_sync(*, full: bool):
        raise RuntimeError("server unreachable")

    message = Message()
    await handle_sync(
        SimpleNamespace(message=message),
        SimpleNamespace(args=[], bot_data={"lightrag_sync": failing_sync}),
    )
    assert "LightRAG sync failed: server unreachable" in message.replies[0][0]


@pytest.mark.asyncio
async def test_status_shows_worker_heartbeat() -> None:
    connection = connect(":memory:", load_vector_extension=False)
    record_heartbeat(connection, now=datetime.now(UTC))
    message = Message()
    await handle_status(
        SimpleNamespace(message=message),
        SimpleNamespace(bot_data={"db": connection}),
    )
    text = message.replies[0][0]
    assert "Worker heartbeat: online" in text


@pytest.mark.asyncio
async def test_status_import_progress_includes_telegram_batches(tmp_path) -> None:
    connection = connect(":memory:", load_vector_extension=False)
    connection.execute(
        "INSERT INTO reels(shortcode, url, source, processing_state, import_batch) "
        "VALUES ('ONE', 'url', 'telegram', 'pending', 'batch-1')"
    )
    connection.execute(
        "INSERT INTO jobs(reel_id, priority, status) VALUES (1, 10, 'queued')"
    )
    connection.commit()
    message = Message()
    await handle_status(
        SimpleNamespace(message=message),
        SimpleNamespace(bot_data={"db": connection, "import_batch_id": "batch-1"}),
    )
    assert "1 total" in message.replies[0][0]
