"""Disk usage reporting for the local ReelBrain data directory."""

from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import Path

from reelbrain.artifacts import MEDIA_SUFFIXES


@dataclass(frozen=True)
class StorageEntry:
    name: str
    path: Path
    bytes: int
    files: int
    exists: bool


@dataclass(frozen=True)
class StorageReport:
    data_dir: Path
    entries: tuple[StorageEntry, ...]
    total_bytes: int
    video_count: int
    transcript_count: int
    backup_count: int
    free_bytes: int | None
    disk_total_bytes: int | None


def format_bytes(value: int) -> str:
    size = float(max(0, value))
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024 or unit == "TB":
            if unit == "B":
                return f"{int(size)} B"
            return f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} TB"


def _directory_stats(path: Path) -> tuple[int, int]:
    if not path.is_dir():
        return 0, 0
    total = 0
    count = 0
    for item in path.rglob("*"):
        if item.is_file():
            try:
                total += item.stat().st_size
            except OSError:
                continue
            count += 1
    return total, count


def _file_size(path: Path) -> int:
    try:
        return path.stat().st_size if path.is_file() else 0
    except OSError:
        return 0


def collect_storage(data_dir: Path | str) -> StorageReport:
    root = Path(data_dir)
    entries: list[StorageEntry] = []

    db_path = root / "reelbrain.db"
    db_bytes = _file_size(db_path)
    for suffix in ("-wal", "-shm"):
        db_bytes += _file_size(root / f"reelbrain.db{suffix}")
    entries.append(
        StorageEntry(
            "database",
            db_path,
            db_bytes,
            1 if db_path.is_file() else 0,
            db_path.is_file(),
        )
    )
    for name in ("downloads", "transcripts", "backups", "logs", "tmp"):
        path = root / name
        size, files = _directory_stats(path)
        entries.append(StorageEntry(name, path, size, files, path.is_dir()))

    downloads = root / "downloads"
    video_count = 0
    if downloads.is_dir():
        video_count = sum(
            1
            for item in downloads.rglob("*")
            if item.is_file() and item.suffix.lower() in MEDIA_SUFFIXES
        )
    transcripts = root / "transcripts"
    transcript_count = (
        sum(1 for item in transcripts.glob("*.txt") if item.is_file())
        if transcripts.is_dir()
        else 0
    )
    backups = root / "backups"
    backup_count = (
        sum(
            1
            for item in backups.glob("*")
            if item.is_file()
            and (
                item.name.endswith(".sqlite3")
                or item.name.endswith(".zip")
                or item.name.endswith(".db")
            )
        )
        if backups.is_dir()
        else 0
    )
    free_bytes = None
    disk_total = None
    try:
        anchor = root if root.exists() else root.parent
        usage = shutil.disk_usage(anchor if anchor.exists() else Path.cwd())
        free_bytes = usage.free
        disk_total = usage.total
    except OSError:
        pass
    total = sum(entry.bytes for entry in entries)
    return StorageReport(
        data_dir=root,
        entries=tuple(entries),
        total_bytes=total,
        video_count=video_count,
        transcript_count=transcript_count,
        backup_count=backup_count,
        free_bytes=free_bytes,
        disk_total_bytes=disk_total,
    )


def render_storage(report: StorageReport) -> str:
    lines = ["<b>Storage usage</b>", ""]
    for entry in report.entries:
        if not entry.exists:
            lines.append(f"{entry.name}: —")
        else:
            detail = f"{format_bytes(entry.bytes)}"
            if entry.files:
                detail += f" · {entry.files} file" + ("s" if entry.files != 1 else "")
            lines.append(f"{entry.name}: {detail}")
    lines.extend(
        [
            "",
            f"Total tracked: {format_bytes(report.total_bytes)}",
            f"Videos: {report.video_count} · Transcripts: {report.transcript_count} "
            f"· Backups: {report.backup_count}",
        ]
    )
    if report.free_bytes is not None:
        line = f"Disk free: {format_bytes(report.free_bytes)}"
        if report.disk_total_bytes:
            line += f" of {format_bytes(report.disk_total_bytes)}"
        lines.append(line)
    lines.append(f"Data folder: {report.data_dir}")
    return "\n".join(lines)
