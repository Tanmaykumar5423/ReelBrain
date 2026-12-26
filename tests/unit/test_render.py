from __future__ import annotations

from datetime import UTC, datetime

from reelbrain.bot.render import (
    MAX_MESSAGE_LENGTH,
    relative_date,
    render_card,
    render_no_results,
    render_search_results,
    split_message,
)


def test_card_escapes_hostile_fields_and_stays_under_telegram_limit() -> None:
    record = {
        "title": "<script>alert('&')</script>",
        "summary": "x" * 10_000,
        "category": "AI & ML",
        "tags": ["<tag>", "safe"],
        "action_items": ["<do this>"],
        "author": "@<author>",
        "url": "https://example.com/reel/1?a=1&b=2",
        "deadline": "2026-10-27",
    }

    rendered = render_card(record, now=datetime(2026, 10, 24, tzinfo=UTC))

    assert "<script>" not in rendered
    assert "&lt;script&gt;" in rendered
    assert "&amp;" in rendered
    assert len(rendered) <= MAX_MESSAGE_LENGTH


def test_relative_date_uses_expected_human_phrases() -> None:
    now = datetime(2026, 10, 24, tzinfo=UTC)

    assert relative_date("2026-10-24", now=now) == "today"
    assert relative_date("2026-10-25", now=now) == "tomorrow"
    assert relative_date("2026-10-27", now=now) == "in 3 days"


def test_search_results_and_no_results_follow_templates() -> None:
    rows = [
        {
            "title": "Cold email",
            "summary": "A useful template",
            "category": "career",
            "saved_at": "2026-10-24T10:00:00Z",
        }
    ]

    rendered = render_search_results("email", rows, total=1)

    assert '<b>1 results for "email"</b>' in rendered
    assert "1. <b>Cold email</b>" in rendered
    assert render_no_results("unknown") == (
        'Nothing matched "unknown". Try fewer words or describe what the reel '
        "was about."
    )


def test_split_message_never_exceeds_telegram_limit() -> None:
    chunks = split_message("a" * (MAX_MESSAGE_LENGTH * 2 + 1))

    assert len(chunks) == 3
    assert all(len(chunk) <= MAX_MESSAGE_LENGTH for chunk in chunks)
