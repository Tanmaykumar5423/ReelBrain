"""Import Instagram and Facebook reel URLs from saved-export files."""

from __future__ import annotations

import sqlite3
import tempfile
import uuid
import zipfile
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from reelbrain.urls import ReelURL, extract_reels

_MAX_ZIP_MEMBERS = 2_000
_MAX_ZIP_BYTES = 250 * 1024 * 1024
_SUPPORTED_SUFFIXES = {".json", ".html", ".htm"}


@dataclass(frozen=True)
class ImportResult:
    found: int
    new: int
    already_saved: int
    shortcodes: list[str]
    message: str
    batch_id: str | None = None


@dataclass(frozen=True)
class ImportProgress:
    batch_id: str | None
    total: int
    queued: int
    running: int
    complete: int
    failed: int


def import_progress(
    connection: sqlite3.Connection, batch_id: str | None = None
) -> ImportProgress:
    filter_sql = " AND r.import_batch = ?" if batch_id else ""
    parameters = (batch_id,) if batch_id else ()
    row = connection.execute(
        "SELECT COUNT(*) AS total, "
        "SUM(CASE WHEN j.status='queued' THEN 1 ELSE 0 END) AS queued, "
        "SUM(CASE WHEN j.status='running' THEN 1 ELSE 0 END) AS running, "
        "SUM(CASE WHEN j.status='done' THEN 1 ELSE 0 END) AS complete, "
        "SUM(CASE WHEN j.status='failed' THEN 1 ELSE 0 END) AS failed "
        "FROM jobs j JOIN reels r ON r.id=j.reel_id "
        "WHERE (r.source='import' OR r.import_batch IS NOT NULL)" + filter_sql,
        parameters,
    ).fetchone()
    return ImportProgress(
        batch_id=batch_id,
        total=row["total"] or 0,
        queued=row["queued"] or 0,
        running=row["running"] or 0,
        complete=row["complete"] or 0,
        failed=row["failed"] or 0,
    )


def _files(root: Path) -> list[Path]:
    if root.is_file():
        return [root] if root.suffix.lower() in {".json", ".html", ".htm"} else []
    return sorted(
        path
        for path in root.rglob("*")
        if path.is_file() and path.suffix.lower() in {".json", ".html", ".htm"}
    )


def _read_urls(path: Path) -> list[ReelURL]:
    text = path.read_text(encoding="utf-8", errors="replace").replace("\\/", "/")
    return extract_reels(text)


def _result(
    found: int,
    new: int,
    already_saved: int,
    shortcodes: list[str],
    message: str,
    batch_id: str | None = None,
) -> ImportResult:
    return ImportResult(found, new, already_saved, shortcodes, message, batch_id)


def import_reels(
    reels: Iterable[ReelURL],
    connection: sqlite3.Connection,
    *,
    batch_id: str | None = None,
) -> ImportResult:
    """Insert unique reels and enqueue one import job per newly saved reel."""
    urls: dict[str, ReelURL] = {}
    for reel in reels:
        urls.setdefault(reel.shortcode, reel)
    found = len(urls)
    batch_id = batch_id or uuid.uuid4().hex
    new_shortcodes: list[str] = []
    already_saved = 0
    with connection:
        for reel in urls.values():
            cursor = connection.execute(
                "INSERT OR IGNORE INTO reels(shortcode, url, source, import_batch) "
                "VALUES (?, ?, 'import', ?)",
                (reel.shortcode, reel.canonical, batch_id),
            )
            if cursor.rowcount == 0:
                already_saved += 1
                continue
            connection.execute(
                "INSERT INTO jobs(reel_id, priority) VALUES (?, 0)",
                (cursor.lastrowid,),
            )
            new_shortcodes.append(reel.shortcode)
    return _result(
        found,
        len(new_shortcodes),
        already_saved,
        new_shortcodes,
        f"Import complete: found {found}, new {len(new_shortcodes)}, "
        f"already saved {already_saved}.",
        batch_id,
    )


def import_path(
    path: str | Path,
    connection: sqlite3.Connection,
    *,
    batch_id: str | None = None,
) -> ImportResult:
    """Import URLs from a file, directory, or ZIP export in one transaction."""
    source = Path(path)
    if not source.exists():
        return _result(0, 0, 0, [], f"Import path does not exist: {source}")

    with tempfile.TemporaryDirectory() as temporary:
        root = source
        if source.is_file() and source.suffix.lower() == ".zip":
            root = Path(temporary) / "export"
            root.mkdir()
            with zipfile.ZipFile(source) as archive:
                members = archive.infolist()
                if len(members) > _MAX_ZIP_MEMBERS:
                    raise ValueError("ZIP export contains too many files")
                total_size = sum(member.file_size for member in members)
                if total_size > _MAX_ZIP_BYTES:
                    raise ValueError("ZIP export is too large to import safely")
                selected_members = []
                for member in members:
                    normalized = member.filename.replace("\\", "/")
                    member_path = PurePosixPath(normalized)
                    if (
                        member_path.is_absolute()
                        or ".." in member_path.parts
                        or member.is_dir()
                        or (member.external_attr >> 16) & 0o170000 == 0o120000
                    ):
                        raise ValueError("ZIP export contains an unsafe path")
                    if Path(normalized).suffix.lower() in _SUPPORTED_SUFFIXES:
                        selected_members.append(member)
                for member in selected_members:
                    archive.extract(member, root)

        candidates = _files(root)
        if not candidates:
            return _result(0, 0, 0, [], "Nothing found: no JSON or HTML export files.")
        saved = [
            candidate
            for candidate in candidates
            if "saved" in str(candidate.relative_to(root)).lower()
        ]
        if root.is_dir() and not saved:
            names = ", ".join(
                str(candidate.relative_to(root)) for candidate in candidates
            )
            return _result(
                0,
                0,
                0,
                [],
                f"No saved-posts file found. Point to a file whose path contains "
                f"'saved'. Found: {names}",
            )
        selected = saved or candidates
        reels: list[ReelURL] = []
        for candidate in selected:
            reels.extend(_read_urls(candidate))

    return import_reels(reels, connection, batch_id=batch_id)
