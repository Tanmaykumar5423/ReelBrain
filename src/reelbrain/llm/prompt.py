"""Prompt construction for reel enrichment."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

SYSTEM_TEMPLATE = """You analyze short-form video content for a personal knowledge base.
Return ONE JSON object and nothing else. All text fields must be in English.
Fields:
- title: string, at most 80 characters
- summary: string, 2 to 3 sentences
- category: string, exactly one of the category keys below
- tags: array of 3 to 8 lowercase strings, 1 to 3 words each
- key_points: array of 2 to 6 strings
- action_items: array of 0 to 4 imperative strings
- time_sensitive: boolean true or false
- deadline: "YYYY-MM-DD" string if a concrete deadline is stated or can be
  resolved, otherwise null
- deadline_confidence: one of "high", "medium", or "low" (a string, never a
  number), or null when deadline is null. "high" = explicit calendar date,
  "medium" = relative date resolved against the upload date, "low" = guess
- deadline_reason: string, at most 120 characters, or null
- source_language: string
Category keys: {category_keys}
Definitions:
{category_definitions}
Do not invent facts, names, numbers, or dates. Use category "other" when needed.
Deadlines must be YYYY-MM-DD or null and relative dates use the upload date."""


def _truncate(value: object, limit: int, *, transcript: bool = False) -> str:
    text = str(value or "").strip()
    if not text:
        return "(none)"
    if len(text) <= limit:
        return text
    if transcript:
        first = int(limit * 0.7)
        last = limit - first - 7
        return f"{text[:first]} [...] {text[-last:]}"
    return text[:limit]


def build_prompt(
    *,
    categories: Sequence[Mapping[str, str]],
    today: str,
    upload_date: str | None,
    author: str | None,
    duration_s: float | int | None,
    caption: str | None,
    transcript: str | None,
    frame_text: str | None,
) -> tuple[str, str]:
    keys = ", ".join(item["key"] for item in categories)
    definitions = "\n".join(
        f"- {item['key']}: {item['description']}" for item in categories
    )
    system = SYSTEM_TEMPLATE.format(
        category_keys=keys, category_definitions=definitions
    )
    user = (
        f"Today: {today}\n"
        f"Reel uploaded: {upload_date or 'unknown'}\n"
        f"Author: {author or '(unknown)'}\n"
        f"Duration: {duration_s if duration_s is not None else 'unknown'}s\n\n"
        f"CAPTION:\n{_truncate(caption, 2000)}\n\n"
        f"TRANSCRIPT:\n{_truncate(transcript, 6000, transcript=True)}\n\n"
        f"ON-SCREEN TEXT:\n{_truncate(frame_text, 1500)}"
    )
    return system, user
