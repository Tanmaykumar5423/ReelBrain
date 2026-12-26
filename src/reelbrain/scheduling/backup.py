"""SQLite online backups and retention."""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime
from pathlib import Path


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
