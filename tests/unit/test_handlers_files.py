from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest

import reelbrain.bot.handlers_files as handlers_files
from reelbrain.bot.handlers_files import (
    handle_bundle,
    handle_transcript,
    handle_video,
)
from reelbrain.db.connection import connect


class Message:
    def __init__(self) -> None:
        self.replies: list[tuple[str, dict]] = []
        self.documents: list[tuple[dict, bytes]] = []

    async def reply_text(self, text, **kwargs):
        self.replies.append((text, kwargs))

    async def reply_document(self, **kwargs):
        self.documents.append((kwargs, Path(kwargs["document"]).read_bytes()))


def _setup(tmp_path: Path):
    connection = connect(":memory:", load_vector_extension=False)
    connection.execute(
        "INSERT INTO reels(shortcode, url, title) "
        "VALUES ('ABC', 'https://instagram.test/reel/ABC', 'Test reel')"
    )
    connection.commit()
    downloads = tmp_path / "downloads"
    transcripts = tmp_path / "transcripts"
    downloads.mkdir()
    transcripts.mkdir()
    (downloads / "ABC.mp4").write_bytes(b"video-bytes")
    (transcripts / "ABC.txt").write_text("transcript words", encoding="utf-8")
    (transcripts / "ABC.json").write_text(
        json.dumps({"shortcode": "ABC"}), encoding="utf-8"
    )
    context = SimpleNamespace(
        args=["1"], bot_data={"db": connection, "data_dir": tmp_path}
    )
    return connection, context


@pytest.mark.asyncio
async def test_video_transcript_and_bundle_handlers_send_saved_files(tmp_path) -> None:
    _, context = _setup(tmp_path)

    video_message = Message()
    await handle_video(SimpleNamespace(message=video_message), context)
    assert video_message.documents[0][0]["filename"] == "ABC.mp4"
    assert video_message.documents[0][1] == b"video-bytes"
    assert video_message.documents[0][0]["supports_streaming"] is True

    transcript_message = Message()
    await handle_transcript(SimpleNamespace(message=transcript_message), context)
    assert transcript_message.documents[0][0]["filename"] == "ABC.txt"
    assert transcript_message.documents[0][1] == b"transcript words"

    bundle_context = SimpleNamespace(args=["ABC"], bot_data=dict(context.bot_data))
    bundle_message = Message()
    await handle_bundle(SimpleNamespace(message=bundle_message), bundle_context)
    kwargs, payload = bundle_message.documents[0]
    assert kwargs["filename"] == "reelbrain-ABC-bundle.zip"
    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        names = set(archive.namelist())
        assert names == {
            "transcript.txt",
            "transcript.json",
            "reel.json",
            "video.mp4",
        }
        assert archive.read("video.mp4") == b"video-bytes"
        assert json.loads(archive.read("reel.json"))["shortcode"] == "ABC"


@pytest.mark.asyncio
async def test_file_handlers_validate_usage_missing_reels_and_missing_files(
    tmp_path,
) -> None:
    connection, context = _setup(tmp_path)
    (tmp_path / "transcripts" / "ABC.txt").unlink()
    (tmp_path / "transcripts" / "ABC.json").unlink()
    (tmp_path / "downloads" / "ABC.mp4").unlink()

    for handler, usage in (
        (handle_video, "/video <id>"),
        (handle_transcript, "/transcript <id>"),
        (handle_bundle, "/bundle <id>"),
    ):
        message = Message()
        await handler(
            SimpleNamespace(message=message),
            SimpleNamespace(args=[], bot_data=context.bot_data),
        )
        assert usage in message.replies[0][0]

        message = Message()
        await handler(
            SimpleNamespace(message=message),
            SimpleNamespace(args=["999"], bot_data=context.bot_data),
        )
        assert "No reel" in message.replies[0][0]
        assert not message.documents

    video_message = Message()
    await handle_video(SimpleNamespace(message=video_message), context)
    assert "No saved video" in video_message.replies[0][0]

    transcript_message = Message()
    await handle_transcript(SimpleNamespace(message=transcript_message), context)
    assert "No saved transcript" in transcript_message.replies[0][0]

    bundle_message = Message()
    await handle_bundle(SimpleNamespace(message=bundle_message), context)
    assert "No saved video or transcript" in bundle_message.replies[0][0]

    # A transcript-only reel still bundles, with generated reel metadata.
    (tmp_path / "transcripts" / "ABC.txt").write_text("only text", encoding="utf-8")
    transcript_only = Message()
    await handle_bundle(SimpleNamespace(message=transcript_only), context)
    payload = transcript_only.documents[0][1]
    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        assert set(archive.namelist()) == {"transcript.txt", "reel.json"}
    assert connection.execute("SELECT COUNT(*) FROM reels").fetchone()[0] == 1


@pytest.mark.asyncio
async def test_video_and_bundle_refuse_files_over_limit(tmp_path, monkeypatch) -> None:
    _, context = _setup(tmp_path)
    monkeypatch.setattr(handlers_files, "MAX_FILE_BYTES", 1)

    video_message = Message()
    await handle_video(SimpleNamespace(message=video_message), context)
    assert "over 50 MB" in video_message.replies[0][0]
    assert not video_message.documents

    bundle_message = Message()
    await handle_bundle(SimpleNamespace(message=bundle_message), context)
    assert "over 50 MB" in bundle_message.replies[0][0]
    assert not bundle_message.documents
