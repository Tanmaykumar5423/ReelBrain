"""Lazy OCR processing for extracted keyframes."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any


def _default_hash(path: Path) -> Any:
    import imagehash
    from PIL import Image

    with Image.open(path) as image:
        return imagehash.phash(image)


def _default_factory() -> Any:
    from rapidocr_onnxruntime import RapidOCR

    return RapidOCR()


def _select_frames(
    frames: list[Path],
    *,
    max_frames: int,
    hash_func: Callable[[Path], Any],
) -> list[Path]:
    def is_duplicate(current: Any, previous: Any) -> bool:
        if current == previous:
            return True
        try:
            return abs(current - previous) <= 4
        except TypeError:
            return False

    unique: list[Path] = []
    hashes: list[Any] = []
    for frame in frames:
        frame_hash = hash_func(frame)
        if any(is_duplicate(frame_hash, previous) for previous in hashes):
            continue
        hashes.append(frame_hash)
        unique.append(frame)
    if len(unique) <= max_frames:
        return unique
    if max_frames == 1:
        return [unique[0]]
    indices = {
        round(index * (len(unique) - 1) / (max_frames - 1))
        for index in range(max_frames)
    }
    return [unique[index] for index in sorted(indices)]


def _rows(result: Any) -> Iterable[tuple[str, float]]:
    if isinstance(result, tuple):
        result = result[0]
    for item in result or []:
        if len(item) >= 3:
            text, confidence = item[1], item[2]
            yield str(text), float(confidence)


def extract_frame_text(
    frames: Iterable[Path | str],
    *,
    max_frames: int = 8,
    confidence_threshold: float = 0.6,
    ocr_factory: Callable[[], Any] | None = None,
    hash_func: Callable[[Path], Any] | None = None,
    logger: Callable[[str], None] | None = None,
) -> str:
    """Extract deduplicated, confident OCR lines without failing the job."""
    frame_paths = [Path(frame) for frame in frames]
    if not frame_paths or max_frames <= 0:
        return ""
    log = logger or (lambda message: None)
    try:
        selected = _select_frames(
            frame_paths,
            max_frames=max_frames,
            hash_func=hash_func or _default_hash,
        )
        engine = (ocr_factory or _default_factory)()
        lines: list[str] = []
        seen: set[str] = set()
        for frame in selected:
            result = engine(str(frame))
            for text, confidence in _rows(result):
                normalized = text.strip()
                if confidence >= confidence_threshold and normalized:
                    key = normalized.casefold()
                    if key not in seen:
                        seen.add(key)
                        lines.append(normalized)
        return "\n".join(lines)
    except Exception as error:
        log(f"OCR failed: {error}")
        return ""
