from __future__ import annotations

import sqlite3
from pathlib import Path
from types import SimpleNamespace

import pytest

import reelbrain.bot.handlers_admin as handlers_admin
from reelbrain.bot.handlers_admin import handle_delete, handle_export, handle_retry
from reelbrain.db.connection import connect


class Message:
    def __init__(self):
        self.replies = []
        self.documents = []
        self.document_bytes = []

    async def reply_text(self, text, **kwargs):
        self.replies.append((text, kwargs))

    async def reply_document(self, **kwargs):
        self.documents.append(kwargs)
        self.document_bytes.append(Path(kwargs["document"]).read_bytes())


def context(connection, **extra):
    return SimpleNamespace(bot_data={"db": connection, **extra})


@pytest.mark.asyncio
async def test_retry_validates_id_and_queues_existing_reel():
    db = connect(":memory:", load_vector_extension=False)
    db.execute("INSERT INTO reels(shortcode,url) VALUES('abc','url')")
    db.commit()
    message = Message()
    await handle_retry(
        SimpleNamespace(message=message),
        SimpleNamespace(args=["1"], bot_data={"db": db}),
    )
    assert db.execute("SELECT status FROM jobs").fetchone()[0] == "queued"
    assert "Queued" in message.replies[-1][0]


@pytest.mark.asyncio
async def test_delete_asks_for_explicit_confirmation():
    db = connect(":memory:", load_vector_extension=False)
    db.execute("INSERT INTO reels(shortcode,url) VALUES('abc','url')")
    db.commit()
    message = Message()
    await handle_delete(
        SimpleNamespace(message=message),
        SimpleNamespace(args=["1"], bot_data={"db": db}),
    )
    assert "permanently" in message.replies[0][0]
    assert db.execute("SELECT COUNT(*) FROM reels").fetchone()[0] == 1


@pytest.mark.asyncio
async def test_export_refuses_database_over_50_mb(tmp_path, monkeypatch):
    path = tmp_path / "db.sqlite"
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE sample(value TEXT)")
    db.close()
    monkeypatch.setattr(handlers_admin, "MAX_EXPORT_BYTES", 1)
    message = Message()
    await handle_export(
        SimpleNamespace(message=message), context(sqlite3.connect(path), db_path=path)
    )
    assert "over 50 MB" in message.replies[0][0]
    assert not message.documents


@pytest.mark.asyncio
async def test_export_sends_database_file(tmp_path):
    path = tmp_path / "db.sqlite"
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE sample(value TEXT)")
    db.execute("INSERT INTO sample VALUES ('snapshot data')")
    db.commit()
    message = Message()
    await handle_export(SimpleNamespace(message=message), context(db, db_path=path))
    assert message.documents[0]["filename"] == "reelbrain.db"
    exported = tmp_path / "export.db"
    exported.write_bytes(message.document_bytes[0])
    copy = sqlite3.connect(exported)
    assert copy.execute("SELECT value FROM sample").fetchone() == ("snapshot data",)
    copy.close()
    db.close()
