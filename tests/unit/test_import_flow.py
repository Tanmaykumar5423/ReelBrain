from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace

import pytest

import reelbrain.bot.handlers_admin as handlers_admin
from reelbrain.bot.handlers_admin import handle_document, handle_status
from reelbrain.db.connection import connect
from reelbrain.importer import import_progress


class FakeMessage:
    def __init__(self, document=None) -> None:
        self.document = document
        self.replies: list[tuple[str, dict]] = []

    async def reply_text(self, text, **kwargs):
        self.replies.append((text, kwargs))
        return self

    async def edit_text(self, text, **kwargs):
        self.replies.append((text, kwargs))


class FakeFile:
    async def download_to_drive(self, custom_path):
        Path(custom_path).write_text("https://www.instagram.com/reel/ONE/")


class FakeDocument:
    file_name = "saved.json"
    file_size = 100

    async def get_file(self):
        return FakeFile()


@pytest.mark.asyncio
async def test_document_import_accepts_small_files_and_reports_progress(tmp_path):
    connection = connect(":memory:", load_vector_extension=False)
    message = FakeMessage(FakeDocument())
    context = SimpleNamespace(bot_data={"db": connection, "import_dir": tmp_path})

    await handle_document(SimpleNamespace(message=message), context)

    assert "Import complete" in message.replies[-1][0]
    assert import_progress(connection).total == 1


@pytest.mark.asyncio
async def test_document_import_refuses_files_over_20_mb(tmp_path):
    connection = connect(":memory:", load_vector_extension=False)
    document = SimpleNamespace(file_name="saved.json", file_size=20 * 1024 * 1024 + 1)
    message = FakeMessage(document)
    context = SimpleNamespace(bot_data={"db": connection, "import_dir": tmp_path})

    await handle_document(SimpleNamespace(message=message), context)

    assert "20 MB" in message.replies[0][0]
    assert import_progress(connection).total == 0


@pytest.mark.asyncio
async def test_document_import_edits_progress_every_30_seconds(tmp_path, monkeypatch):
    connection = connect(":memory:", load_vector_extension=False)
    message = FakeMessage(FakeDocument())
    context = SimpleNamespace(bot_data={"db": connection, "import_dir": tmp_path})
    gate = asyncio.Event()
    wait_timeouts = []

    async def fake_to_thread(function, *args, **kwargs):
        await gate.wait()
        return function(*args, **kwargs)

    async def fake_wait(futures, *, timeout):
        wait_timeouts.append(timeout)
        if len(wait_timeouts) == 1:
            await asyncio.sleep(0)
            return set(), futures
        gate.set()
        await asyncio.gather(*futures)
        return futures, set()

    monkeypatch.setattr(handlers_admin.asyncio, "to_thread", fake_to_thread)
    monkeypatch.setattr(handlers_admin.asyncio, "wait", fake_wait)

    await handle_document(SimpleNamespace(message=message), context)

    assert wait_timeouts == [30, 30]
    assert any("Importing… 0/0 complete." in text for text, _ in message.replies)
    assert "Import complete" in message.replies[-1][0]


@pytest.mark.asyncio
async def test_status_reports_import_progress():
    connection = connect(":memory:", load_vector_extension=False)
    connection.execute(
        "INSERT INTO reels(shortcode, url, source) VALUES ('ONE', 'url', 'import')"
    )
    connection.execute(
        "INSERT INTO jobs(reel_id, priority, status) VALUES (1, 0, 'queued')"
    )
    connection.commit()
    message = FakeMessage()

    await handle_status(
        SimpleNamespace(message=message),
        SimpleNamespace(bot_data={"db": connection}),
    )

    assert "1 total" in message.replies[0][0]
    assert "0 complete" in message.replies[0][0]
