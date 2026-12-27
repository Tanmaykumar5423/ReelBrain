from __future__ import annotations

import hashlib
import json
import zipfile
from datetime import UTC, datetime, timedelta

from reelbrain.scheduling.backup import backup_media
from reelbrain.storage import collect_storage, format_bytes, render_storage


def test_storage_report_counts_artifacts_and_renders(tmp_path) -> None:
    downloads = tmp_path / "downloads"
    transcripts = tmp_path / "transcripts"
    backups = tmp_path / "backups"
    downloads.mkdir()
    transcripts.mkdir()
    backups.mkdir()
    (downloads / "ONE.mp4").write_bytes(b"v" * 10)
    (downloads / "instagram").mkdir()
    (downloads / "instagram" / "TWO.mp4").write_bytes(b"v" * 5)
    (transcripts / "ONE.txt").write_text("hello", encoding="utf-8")
    (transcripts / "ONE.json").write_text("{}", encoding="utf-8")
    (backups / "reelbrain-20260101T000000Z.sqlite3").write_bytes(b"db")
    (tmp_path / "reelbrain.db").write_bytes(b"database")

    report = collect_storage(tmp_path)

    assert report.video_count == 2
    assert report.transcript_count == 1
    assert report.backup_count == 1
    assert report.total_bytes >= 10 + 5 + 5 + 2 + 2 + 8
    text = render_storage(report)
    assert "Storage usage" in text
    assert "downloads:" in text
    assert "Videos: 2" in text
    assert "Data folder:" in text
    assert str(tmp_path) in text
    assert format_bytes(0) == "0 B"
    assert format_bytes(1536) == "1.5 KB"


def test_backup_media_archives_files_and_manifest_with_retention(tmp_path) -> None:
    data = tmp_path / "data"
    (data / "downloads").mkdir(parents=True)
    (data / "transcripts").mkdir()
    video = data / "downloads" / "ONE.mp4"
    video.write_bytes(b"video-bytes")
    transcript = data / "transcripts" / "ONE.txt"
    transcript.write_text("spoken words", encoding="utf-8")
    backup_dir = tmp_path / "backups"
    now = datetime(2026, 1, 1, tzinfo=UTC)

    outputs = [
        backup_media(data, backup_dir, keep=2, now=now + timedelta(days=index))
        for index in range(3)
    ]

    remaining = sorted(backup_dir.glob("reelbrain-media-*.zip"))
    assert len(remaining) == 2
    assert outputs[-1].exists()
    with zipfile.ZipFile(outputs[-1]) as archive:
        names = set(archive.namelist())
        assert {"downloads/ONE.mp4", "transcripts/ONE.txt", "manifest.json"} <= names
        manifest = json.loads(archive.read("manifest.json"))
        assert manifest["file_count"] == 2
        assert manifest["total_bytes"] == len(b"video-bytes") + len(b"spoken words")
        entries = {entry["path"]: entry for entry in manifest["files"]}
        assert (
            entries["downloads/ONE.mp4"]["sha256"]
            == hashlib.sha256(b"video-bytes").hexdigest()
        )
    # Retention keeps the two newest archives.
    assert outputs[0] not in remaining


def test_backup_media_works_when_no_media_exists(tmp_path) -> None:
    target = backup_media(tmp_path / "empty", tmp_path / "backups", keep=1)
    with zipfile.ZipFile(target) as archive:
        manifest = json.loads(archive.read("manifest.json"))
    assert manifest["file_count"] == 0
    assert manifest["files"] == []
