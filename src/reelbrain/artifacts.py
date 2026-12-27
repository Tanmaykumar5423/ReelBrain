"""Safe lookup of persisted media and transcript artifacts."""

from __future__ import annotations

import re
from pathlib import Path

from reelbrain.db.reels import ReelsRepository

MEDIA_SUFFIXES = (".mp4", ".mkv", ".webm", ".mov", ".m4v", ".avi")
_UNSAFE_RE = re.compile(r"[^A-Za-z0-9._-]+")


def artifact_stem(value: object) -> str:
    """Return a filesystem-safe artifact stem for a shortcode or id."""
    raw = str(value).strip()
    stem = _UNSAFE_RE.sub("_", raw).strip("._")
    return stem or "reel"


def _within(root: Path, candidate: Path) -> bool:
    try:
        return candidate.resolve().is_relative_to(root.resolve())
    except OSError:
        return False


def find_video(data_dir: Path | str, shortcode: str) -> Path | None:
    """Locate the saved video for a reel inside ``<data_dir>/downloads``."""
    root = Path(data_dir) / "downloads"
    if not root.is_dir():
        return None
    stem = artifact_stem(shortcode)
    for suffix in MEDIA_SUFFIXES:
        candidate = root / f"{stem}{suffix}"
        if candidate.is_file() and _within(root, candidate):
            return candidate
    # Legacy gallery-dl layout: downloads/instagram/<shortcode>/<file>.
    legacy = root / "instagram" / stem
    if legacy.is_dir() and _within(root, legacy):
        videos = sorted(
            (
                path
                for path in legacy.rglob("*")
                if path.is_file() and path.suffix.lower() in MEDIA_SUFFIXES
            ),
            key=lambda path: (-path.stat().st_size, str(path)),
        )
        for candidate in videos:
            if _within(root, candidate):
                return candidate
    return None


def find_transcript(data_dir: Path | str, shortcode: str) -> Path | None:
    """Locate the saved transcript text file for a reel."""
    root = Path(data_dir) / "transcripts"
    candidate = root / f"{artifact_stem(shortcode)}.txt"
    if candidate.is_file() and _within(root, candidate):
        return candidate
    return None


def find_transcript_metadata(data_dir: Path | str, shortcode: str) -> Path | None:
    """Locate the saved transcript metadata sidecar for a reel."""
    root = Path(data_dir) / "transcripts"
    candidate = root / f"{artifact_stem(shortcode)}.json"
    if candidate.is_file() and _within(root, candidate):
        return candidate
    return None


def resolve_reel_token(connection, token: str):
    """Resolve a reel by numeric id, optional ``r`` prefix, or shortcode."""
    clean = str(token or "").strip()
    if not clean:
        return None
    repository = ReelsRepository(connection)
    candidate = clean[1:] if clean[:1].lower() == "r" and clean[1:].isdigit() else clean
    if candidate.isdigit():
        row = repository.get_by_id(int(candidate))
        if row is not None:
            return row
    row = repository.get_by_shortcode(clean)
    if row is not None:
        return row
    if candidate != clean:
        return repository.get_by_shortcode(candidate)
    return None
