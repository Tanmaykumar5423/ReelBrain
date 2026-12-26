from __future__ import annotations

from datetime import date

import pytest

from reelbrain.llm.postprocess import postprocess
from reelbrain.llm.prompt import build_prompt
from reelbrain.llm.schema import ReelEnrichment, parse_enrichment


def base(**overrides):
    value = {
        "title": "A title",
        "summary": "A summary",
        "category": "ai",
        "tags": [],
        "key_points": [],
        "action_items": [],
        "time_sensitive": False,
        "deadline": None,
        "deadline_confidence": None,
        "deadline_reason": None,
        "source_language": "en",
    }
    value.update(overrides)
    return ReelEnrichment.model_validate(value)


def test_schema_parses_fenced_json_with_surrounding_prose() -> None:
    result = parse_enrichment(
        'Example {not the result}\nHere is the result:\n{"title":"T"}'
    )
    assert result.title == "T"


def test_postprocess_normalizes_category_tags_and_title() -> None:
    result = postprocess(
        base(
            category="fitness",
            tags=["#AI", "ai", " Python ", "x" * 100],
            title="one two three four five six seven eight nine ten " * 5,
        ),
        categories=["ai", "other"],
    )
    assert result.category == "other"
    assert result.tags == ["ai", "python", "x" * 100][:8]
    assert len(result.title) <= 80
    assert result.title.endswith("…")


@pytest.mark.parametrize(
    ("deadline", "expected"),
    [
        ("2026-13-45", None),
        ("tomorrow", None),
        ("2026-10-19", None),
        ("2028-10-24", None),
        ("2026-10-24", "2026-10-24"),
    ],
)
def test_postprocess_validates_deadline(deadline, expected) -> None:
    result = postprocess(
        base(deadline=deadline, deadline_confidence="high"),
        categories=["ai", "other"],
        today=date(2026, 10, 24),
    )
    assert result.deadline == expected


def test_postprocess_flags_timing_and_partial_summary() -> None:
    result = postprocess(
        base(
            summary="",
            time_sensitive=True,
            deadline=None,
            deadline_confidence=None,
        ),
        categories=["ai", "other"],
        caption="A caption excerpt",
    )
    assert result.summary == "A caption excerpt"
    assert result.partial is True
    assert result.ask_timing is True


def test_postprocess_low_confidence_and_false_time_sensitive_rules() -> None:
    low = postprocess(
        base(deadline="2026-10-25", deadline_confidence="low"),
        categories=["ai", "other"],
        today=date(2026, 10, 24),
    )
    kept = postprocess(
        base(
            time_sensitive=False,
            deadline="2026-10-25",
            deadline_confidence="high",
        ),
        categories=["ai", "other"],
        today=date(2026, 10, 24),
    )
    assert low.create_reminders is False
    assert low.ask_timing is True
    assert kept.deadline == "2026-10-25"
    assert kept.ask_timing is False


def test_postprocess_treats_missing_confidence_as_low_and_rejects_preupload_date():
    result = postprocess(
        base(deadline="2026-10-23"),
        categories=["ai", "other"],
        today=date(2026, 10, 24),
        upload_date=date(2026, 10, 24),
    )
    assert result.deadline is None
    assert result.create_reminders is False
    valid = postprocess(
        base(deadline="2026-10-25"),
        categories=["ai", "other"],
        today=date(2026, 10, 24),
    )
    assert valid.create_reminders is False
    assert valid.ask_timing is True


def test_prompt_contains_categories_dates_and_transcript_boundary() -> None:
    system, user = build_prompt(
        categories=[{"key": "ai", "label": "AI", "description": "models"}],
        today="2026-10-24",
        upload_date="2026-10-20",
        author="@alice",
        duration_s=30,
        caption="caption",
        transcript="t" * 6001,
        frame_text="frame",
    )
    assert "ai" in system and "models" in system
    assert 'one of "high", "medium", or "low"' in system
    assert "never a" in system
    assert "2026-10-24" in user and "2026-10-20" in user
    assert len(user.split("TRANSCRIPT:\n", 1)[1].split("\n\nON-SCREEN", 1)[0]) <= 6015
    assert " [...] " in user
    assert len(system + user) < 12000
