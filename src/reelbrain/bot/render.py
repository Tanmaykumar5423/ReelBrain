"""HTML-safe Telegram message rendering."""

from __future__ import annotations

import html
import json
from collections.abc import Mapping, Sequence
from datetime import UTC, date, datetime

MAX_MESSAGE_LENGTH = 4096


def escape(value: object) -> str:
    return html.escape(str(value), quote=True)


def truncate(value: object, limit: int, suffix: str = "…") -> str:
    text = escape(value)
    if len(text) <= limit:
        return text
    return text[: max(0, limit - len(suffix))] + suffix


def _limit(text: str, limit: int = MAX_MESSAGE_LENGTH) -> str:
    if len(text) <= limit:
        return text
    return text[: max(0, limit - 1)] + "…"


def _parse_date(value: object) -> date:
    text = str(value)
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return date.fromisoformat(str(value)[:10])
    return parsed.date()


def relative_date(value: object, *, now: datetime | None = None) -> str:
    current = (now or datetime.now(UTC)).date()
    delta = (_parse_date(value) - current).days
    if delta == 0:
        return "today"
    if delta == 1:
        return "tomorrow"
    if delta == -1:
        return "yesterday"
    return f"in {delta} days" if delta > 0 else f"{abs(delta)} days ago"


def _list_value(value: object) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except json.JSONDecodeError:
            return [value] if value else []
    if isinstance(value, Sequence) and not isinstance(value, str | bytes):
        return [str(item) for item in value]
    return []


def _category(value: object) -> str:
    return escape(value or "Uncategorized")


def render_card(record: Mapping[str, object], *, now: datetime | None = None) -> str:
    title = truncate(record.get("title") or "Untitled reel", 500)
    summary = truncate(record.get("summary") or record.get("caption") or "", 1800)
    tags = " ".join(
        f"#{escape(tag).replace(' ', '-')}" for tag in _list_value(record.get("tags"))
    )
    lines = [
        f"<b>{title}</b>",
        summary,
        "",
        f"{_category(record.get('category'))}  ·  {tags}",
    ]
    deadline = record.get("deadline")
    if deadline:
        lines.append(
            f"⏰ <b>Deadline: {escape(deadline)}</b> "
            f"({relative_date(deadline, now=now)})"
        )
    actions = _list_value(record.get("action_items"))
    if actions:
        lines.append(f"To do: {'; '.join(escape(item) for item in actions)}")
    author = record.get("author")
    author_text = escape(author) if author else ""
    url = escape(
        record.get("url") or "",
    )
    lines.append(f'{author_text}  ·  <a href="{url}">Open reel</a>')
    return _limit("\n".join(lines))


def render_partial(
    record: Mapping[str, object],
    what_failed: str,
    retry_hint: str,
) -> str:
    return _limit(
        "\n".join(
            [
                "<b>Saved with limited info</b>",
                truncate(record.get("caption") or "", 200),
                "",
                f"I couldn't {escape(what_failed)}. "
                f"I'll retry automatically {escape(retry_hint)}.",
                "",
                f"{escape(record.get('author') or '')}  ·  "
                f'<a href="{escape(record.get("url") or "")}">Open reel</a>',
            ]
        ),
    )


def render_failure(attempts: int, url: str) -> str:
    return (
        f"I couldn't process this reel after {escape(attempts)} tries. "
        "The link and caption are saved, so it's still searchable.\n"
        f'<a href="{escape(url)}">Open reel</a>'
    )


def render_search_results(
    query: str,
    rows: Sequence[Mapping[str, object]],
    *,
    total: int | None = None,
) -> str:
    count = total if total is not None else len(rows)
    lines = [f'<b>{count} results for "{escape(query)}"</b>', ""]
    for index, row in enumerate(rows[:5], start=1):
        try:
            summary_value = row["summary"]
            saved_value = row["saved_at"]
            title_value = row["title"]
            category_value = row["category"]
        except (KeyError, IndexError):
            summary_value = saved_value = title_value = category_value = ""
        summary = truncate(summary_value or "", 110)
        saved = str(saved_value or "")[:10]
        lines.extend(
            [
                f"{index}. <b>{truncate(title_value or 'Untitled reel', 500)}</b>",
                f"   {_category(category_value)} · {escape(saved)}",
                f"   {summary}…",
                "",
            ]
        )
    return _limit("\n".join(lines).rstrip())


def render_no_results(query: str, filters: str | None = None) -> str:
    text = (
        f'Nothing matched "{escape(query)}". '
        "Try fewer words or describe what the reel was about."
    )
    if filters:
        text += f" Filters applied: {escape(filters)}."
    return text


def render_reminder(
    record: Mapping[str, object],
    when_phrase: str,
) -> str:
    return _limit(
        f"⏰ <b>{truncate(record.get('title') or 'Untitled reel', 500)}</b>\n"
        f"{escape(when_phrase)}: {escape(record.get('deadline') or '')}\n"
        f"{truncate(record.get('summary') or '', 140)}\n\n"
        f'<a href="{escape(record.get("url") or "")}">Open reel</a>',
    )


def render_timing_question(record: Mapping[str, object]) -> str:
    title = truncate(record.get("title") or "Untitled reel", 500)
    return f"This looks time-sensitive: <b>{title}</b>\nWhen does it matter?"


def render_status(
    queued: int,
    running: int,
    failed: int,
    last_processed: object,
    total: int,
    partial: int,
) -> str:
    relative = relative_date(last_processed) if last_processed else "never"
    return (
        "<b>ReelBrain status</b>\n"
        f"Queue: {queued} waiting · {running} running · {failed} failed\n"
        f"Last reel processed: {escape(relative)}\n"
        f"Total saved: {total}  ({partial} partial)"
    )


def render_answer(
    question: str,
    answer: str,
    sources: Sequence[Mapping[str, object]],
    *,
    provider: str | None = None,
) -> str:
    """Render a grounded /ask answer with numbered source citations."""
    del question
    lines = ["<b>Answer</b>", escape(answer.strip())]
    if provider:
        lines.append(f"<i>via {escape(provider)}</i>")
    if sources:
        lines.extend(["", "<b>Sources</b>"])
        for index, source in enumerate(sources, start=1):
            title = truncate(source.get("title") or "Untitled reel", 300)
            category = escape(source.get("category") or "Uncategorized")
            url = escape(source.get("url") or "")
            lines.append(
                f'[{index}] <b>{title}</b> · {category} · <a href="{url}">Open reel</a>'
            )
    return _limit("\n".join(lines))


def split_message(text: str, limit: int = MAX_MESSAGE_LENGTH) -> list[str]:
    if limit <= 0:
        raise ValueError("message limit must be positive")
    return [text[index : index + limit] for index in range(0, len(text), limit)] or [""]
