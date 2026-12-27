"""Grounded question answering over saved reels with numbered citations."""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from typing import Any

ASK_SYSTEM_PROMPT = (
    "You answer questions using ONLY the numbered reel sources provided. "
    "Cite supporting sources inline with their bracketed numbers, for example "
    "[1] or [2]. If the sources do not contain the answer, say so plainly. "
    "Never invent deadlines, links, numbers, or facts. Keep the answer concise: "
    "2-6 short sentences or a short bullet list."
)

_CITATION_RE = re.compile(r"\[(\d+)\]")


def _text(value: object) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _items(value: object) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        raw = value.strip()
        if not raw:
            return []
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            return [raw]
        value = parsed
    if isinstance(value, list | tuple):
        return [str(item).strip() for item in value if str(item).strip()]
    return []


def compact_source(row: Mapping[str, Any] | Any) -> dict[str, Any]:
    """Extract the fields used for prompts, citations, and message rendering."""

    def get(key: str, default: Any = None) -> Any:
        if hasattr(row, "__getitem__"):
            try:
                return row[key]
            except (KeyError, IndexError):
                return default
        return getattr(row, key, default)

    return {
        "id": get("id"),
        "shortcode": _text(get("shortcode")),
        "title": _text(get("title")) or "Untitled reel",
        "url": _text(get("url")),
        "category": _text(get("category")),
        "summary": _text(get("summary")),
        "caption": _text(get("caption")),
        "key_points": _items(get("key_points")),
        "action_items": _items(get("action_items")),
        "deadline": _text(get("deadline")),
        "transcript": _text(get("transcript")),
        "frame_text": _text(get("frame_text")),
    }


def _excerpt(text: str, limit: int) -> str:
    cleaned = " ".join(text.split())
    if len(cleaned) <= limit:
        return cleaned
    return cleaned[: max(0, limit - 1)].rstrip() + "…"


def build_prompt(
    question: str,
    rows: Sequence[Mapping[str, Any] | Any],
    *,
    transcript_chars: int = 700,
) -> tuple[str, str]:
    """Build the grounded prompt for a question and the sources to cite."""
    lines = [f"Question: {question.strip()}", "", "Sources:"]
    for index, row in enumerate(rows, start=1):
        source = compact_source(row)
        lines.append(f"[{index}] {source['title']}")
        if source["category"]:
            lines.append(f"Category: {source['category']}")
        if source["summary"]:
            lines.append(f"Summary: {source['summary']}")
        if source["key_points"]:
            lines.append("Key points: " + "; ".join(source["key_points"]))
        if source["action_items"]:
            lines.append("Action items: " + "; ".join(source["action_items"]))
        if source["deadline"]:
            lines.append(f"Deadline: {source['deadline']}")
        if source["transcript"]:
            lines.append(
                "Transcript excerpt: "
                + _excerpt(source["transcript"], transcript_chars)
            )
        elif source["frame_text"]:
            lines.append("On-screen text: " + _excerpt(source["frame_text"], 400))
        elif source["caption"]:
            lines.append("Caption: " + _excerpt(source["caption"], 400))
        lines.append("")
    lines.append(
        "Answer the question using these sources only, citing them as [1], [2], etc."
    )
    return ASK_SYSTEM_PROMPT, "\n".join(lines).strip()


def extractive_answer(
    question: str,
    rows: Sequence[Mapping[str, Any] | Any],
) -> str:
    """Return a source-backed fallback answer when no LLM is available."""
    del question
    parts: list[str] = []
    for index, row in enumerate(rows, start=1):
        source = compact_source(row)
        snippet = source["summary"]
        if not snippet and source["key_points"]:
            snippet = _excerpt(source["key_points"][0], 240)
        if not snippet:
            snippet = _excerpt(
                source["caption"] or source["transcript"] or source["frame_text"],
                240,
            )
        if not snippet:
            snippet = source["title"]
        parts.append(f"[{index}] {source['title']}: {snippet}")
    return "\n".join(parts) if parts else "I couldn't find anything saved about that."


def cited_indexes(answer: str, source_count: int) -> list[int]:
    """Return valid, unique 1-based citation indexes referenced by an answer."""
    seen: list[int] = []
    for match in _CITATION_RE.finditer(answer or ""):
        index = int(match.group(1))
        if 1 <= index <= source_count and index not in seen:
            seen.append(index)
    return seen
