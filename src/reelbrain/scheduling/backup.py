"""SQLite online backups, media archives, and retention."""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import tempfile
import zipfile
from datetime import UTC, datetime
from pathlib import Path

MEDIA_BACKUP_PREFIX = "reelbrain-media-"


def backup_database(
    database_path: Path | str,
    backup_dir: Path | str,
    *,
    keep: int = 7,
    now: datetime | None = None,
) -> Path:
    """Create a consistent VACUUM INTO backup and prune older copies."""
    if keep < 1:
        raise ValueError("backup retention must be at least one")
    source = Path(database_path)
    directory = Path(backup_dir)
    directory.mkdir(parents=True, exist_ok=True)
    timestamp = (now or datetime.now(UTC)).astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")
    target = directory / f"reelbrain-{timestamp}.sqlite3"
    connection = sqlite3.connect(str(source), timeout=5)
    try:
        connection.execute("VACUUM INTO ?", (str(target.resolve()),))
    finally:
        connection.close()
    backups = sorted(
        directory.glob("reelbrain-*.sqlite3"),
        key=lambda item: item.stat().st_mtime,
        reverse=True,
    )
    for old in backups[keep:]:
        old.unlink(missing_ok=True)
    return target


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def backup_media(
    data_dir: Path | str,
    backup_dir: Path | str,
    *,
    keep: int = 7,
    now: datetime | None = None,
) -> Path:
    """Archive persisted videos, transcripts, and a manifest with retention."""
    if keep < 1:
        raise ValueError("backup retention must be at least one")
    root = Path(data_dir)
    directory = Path(backup_dir)
    directory.mkdir(parents=True, exist_ok=True)
    timestamp = (now or datetime.now(UTC)).astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")
    target = directory / f"{MEDIA_BACKUP_PREFIX}{timestamp}.zip"
    entries: list[tuple[Path, str]] = []
    for subdirectory in ("downloads", "transcripts"):
        source = root / subdirectory
        if not source.is_dir():
            continue
        for item in sorted(source.rglob("*")):
            if item.is_file() and not item.is_symlink():
                entries.append((item, item.relative_to(root).as_posix()))
    manifest_entries: list[dict[str, object]] = []
    handle_fd, temporary_name = tempfile.mkstemp(
        prefix=target.name + ".", suffix=".tmp", dir=str(directory)
    )
    os.close(handle_fd)
    temporary_path = Path(temporary_name)
    try:
        with zipfile.ZipFile(temporary_path, "w") as archive:
            for item, relative in entries:
                try:
                    size = item.stat().st_size
                    digest = _sha256(item)
                except OSError:
                    continue
                archive.write(item, relative, compress_type=zipfile.ZIP_STORED)
                manifest_entries.append(
                    {"path": relative, "bytes": size, "sha256": digest}
                )
            manifest = {
                "created_at": timestamp,
                "file_count": len(manifest_entries),
                "total_bytes": sum(int(entry["bytes"]) for entry in manifest_entries),
                "files": manifest_entries,
            }
            archive.writestr(
                "manifest.json",
                json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True)
                + "\n",
            )
        os.replace(temporary_path, target)
    except BaseException:
        temporary_path.unlink(missing_ok=True)
        raise
    backups = sorted(
        directory.glob(f"{MEDIA_BACKUP_PREFIX}*.zip"),
        key=lambda item: item.stat().st_mtime,
        reverse=True,
    )
    for old in backups[keep:]:
        old.unlink(missing_ok=True)
    return target
