from __future__ import annotations

from types import SimpleNamespace

import pytest

from reelbrain.bot.handlers_capture import (
    batch_progress_text,
    capture_message,
    follow_batch_progress,
)
from reelbrain.db.connection import connect
from reelbrain.importer import import_progress


class Message:
    def __init__(self, connection, text: str, *, editable: bool = False) -> None:
        self.connection = connection
        self.text = text
        self.replies: list[str] = []
        self.edits: list[str] = []
        if editable:
            self.edit_text = self._edit_text

    async def reply_text(self, text: str):
        self.replies.append(text)
        return self

    async def _edit_text(self, text: str):
        self.edits.append(text)


@pytest.mark.asyncio
async def test_multi_link_capture_sets_batch_and_status_progress() -> None:
    connection = connect(":memory:", load_vector_extension=False)
    message = Message(
        connection,
        "https://instagram.com/reel/ONE/ and https://instagram.com/reel/TWO/",
    )
    context = SimpleNamespace(bot_data={"db": connection})

    await capture_message(SimpleNamespace(message=message), context)

    rows = connection.execute("SELECT import_batch FROM reels ORDER BY id").fetchall()
    assert len(rows) == 2
    batch_ids = {row["import_batch"] for row in rows}
    assert len(batch_ids) == 1 and None not in batch_ids
    batch_id = next(iter(batch_ids))
    assert context.bot_data["import_batch_id"] == batch_id
    progress = import_progress(connection, batch_id)
    assert (progress.total, progress.queued, progress.complete) == (2, 2, 0)
    assert message.replies == ["Saved 2 reels."]


@pytest.mark.asyncio
async def test_follow_batch_progress_edits_ack_with_counts() -> None:
    connection = connect(":memory:", load_vector_extension=False)
    connection.execute(
        "INSERT INTO reels(shortcode, url, source, processing_state, import_batch) "
        "VALUES ('ONE', 'url', 'telegram', 'pending', 'batch-1')"
    )
    connection.execute(
        "INSERT INTO jobs(reel_id, priority, status) VALUES (1, 10, 'queued')"
    )
    connection.commit()
    message = Message(connection, "", editable=True)

    await follow_batch_progress(
        message,
        connection,
        "batch-1",
        "Saved 1 reel.",
        interval=0,
        max_polls=1,
    )

    assert message.edits
    text = message.edits[0]
    assert "Saved 1 reel." in text
    assert "Progress: 0/1 complete" in text
    assert "1 queued" in text

    progress = import_progress(connection, "batch-1")
    rendered = batch_progress_text(
        "Saved 1 reel.",
        SimpleNamespace(complete=1, total=1, running=0, queued=0, failed=0),
    )
    assert rendered == "Saved 1 reel.\nProgress: 1/1 complete"
    assert progress.total == 1
