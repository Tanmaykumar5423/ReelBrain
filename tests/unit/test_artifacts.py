from __future__ import annotations

from pathlib import Path

from reelbrain.artifacts import (
    artifact_stem,
    find_transcript,
    find_transcript_metadata,
    find_video,
    resolve_reel_token,
)
from reelbrain.db.connection import connect


def test_find_video_and_transcript_in_direct_layout(tmp_path: Path) -> None:
    downloads = tmp_path / "downloads"
    transcripts = tmp_path / "transcripts"
    downloads.mkdir()
    transcripts.mkdir()
    video = downloads / "ABC_123.mp4"
    video.write_bytes(b"video")
    transcript = transcripts / "ABC_123.txt"
    transcript.write_text("hello", encoding="utf-8")
    metadata = transcripts / "ABC_123.json"
    metadata.write_text("{}", encoding="utf-8")

    assert artifact_stem("ABC/123") == "ABC_123"
    assert find_video(tmp_path, "ABC_123") == video
    assert find_transcript(tmp_path, "ABC_123") == transcript
    assert find_transcript_metadata(tmp_path, "ABC_123") == metadata


def test_find_video_supports_legacy_instagram_folder(tmp_path: Path) -> None:
    legacy = tmp_path / "downloads" / "instagram" / "LEGACY"
    legacy.mkdir(parents=True)
    video = legacy / "LEGACY.mp4"
    video.write_bytes(b"legacy")
    (legacy / "cover.jpg").write_bytes(b"image")

    assert find_video(tmp_path, "LEGACY") == video


def test_missing_or_unsafe_lookups_return_none(tmp_path: Path) -> None:
    assert find_video(tmp_path, "../outside") is None
    assert find_transcript(tmp_path, "missing") is None
    assert find_transcript_metadata(tmp_path, "missing") is None


def test_resolve_reel_token_accepts_id_r_prefix_and_shortcode() -> None:
    connection = connect(":memory:", load_vector_extension=False)
    connection.execute(
        "INSERT INTO reels(shortcode, url) VALUES ('CODE1', 'https://example.test')"
    )
    connection.commit()

    assert resolve_reel_token(connection, "1")["shortcode"] == "CODE1"
    assert resolve_reel_token(connection, "r1")["shortcode"] == "CODE1"
    assert resolve_reel_token(connection, "CODE1")["id"] == 1
    assert resolve_reel_token(connection, "missing") is None
    assert resolve_reel_token(connection, "") is None
