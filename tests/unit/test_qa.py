from __future__ import annotations

import sqlite3
from types import SimpleNamespace

import pytest

from reelbrain.bot.handlers_search import handle_ask
from reelbrain.bot.render import render_answer
from reelbrain.db.connection import connect
from reelbrain.llm.router import LLMRouter
from reelbrain.qa import (
    build_prompt,
    cited_indexes,
    compact_source,
    extractive_answer,
)


class Message:
    def __init__(self, text: str) -> None:
        self.text = text
        self.replies: list[tuple[str, dict]] = []

    async def reply_text(self, text, **kwargs):
        self.replies.append((text, kwargs))


def _rows():
    connection = connect(":memory:", load_vector_extension=False)
    connection.execute(
        "INSERT INTO reels(shortcode, url, title, category, summary, key_points, "
        "transcript, frame_text, deadline) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            "ONE",
            "https://instagram.test/reel/ONE",
            "Study routine",
            "productivity",
            "A daily study routine helps consistency.",
            '["Study at the same time"]',
            "Make a schedule and review daily.",
            "STUDY DAILY",
            "2026-12-30",
        ),
    )
    connection.commit()
    return list(connection.execute("SELECT * FROM reels"))


def test_build_prompt_includes_numbered_sources_and_excerpts() -> None:
    system, user = build_prompt("How do I study?", _rows(), transcript_chars=12)
    assert "Cite supporting sources" in system
    assert "[1] Study routine" in user
    assert "Category: productivity" in user
    assert "Summary: A daily study routine helps consistency." in user
    assert "Key points: Study at the same time" in user
    assert "Action items:" not in user
    assert "Deadline: 2026-12-30" in user
    assert "Transcript excerpt: Make a sche…" in user


def test_build_prompt_falls_back_to_frame_text_and_caption() -> None:
    rows = [
        {"title": "Frames", "frame_text": "ON SCREEN", "transcript": ""},
        {"title": "Caption only", "caption": "Caption text"},
    ]
    _, user = build_prompt("question", rows)
    assert "On-screen text: ON SCREEN" in user
    assert "Caption: Caption text" in user


def test_extractive_answer_and_citation_parsing() -> None:
    rows = _rows()
    answer = extractive_answer("study", rows)
    assert "[1] Study routine: A daily study routine helps consistency." in answer
    assert cited_indexes("See [1], [2], and [1] plus [9].", 2) == [1, 2]
    assert compact_source(rows[0])["key_points"] == ["Study at the same time"]
    assert extractive_answer("x", []) == "I couldn't find anything saved about that."


@pytest.mark.asyncio
async def test_handle_ask_uses_injected_answerer_and_citations() -> None:
    connection = connect(":memory:", load_vector_extension=False)
    connection.execute(
        "INSERT INTO reels(shortcode, url, title, category, summary) "
        "VALUES ('ONE', 'https://instagram.test/reel/ONE', 'Study routine', "
        "'productivity', 'Study daily.')"
    )
    connection.commit()
    message = Message("/ask how to study")
    context = SimpleNamespace(
        args=["how", "to", "study"],
        bot_data={
            "db": connection,
            "search": lambda db, query, limit: list(
                db.execute("SELECT * FROM reels ORDER BY id")
            ),
            "answerer": lambda system, user: ("Study daily [1].", "fake-provider"),
        },
    )

    await handle_ask(SimpleNamespace(message=message), context)

    text, kwargs = message.replies[0]
    assert "Study daily [1]." in text
    assert "via fake-provider" in text
    assert "[1] <b>Study routine</b>" in text
    assert kwargs["parse_mode"] == "HTML"
    assert kwargs["reply_markup"].inline_keyboard[0][0].callback_data == "open:1"


@pytest.mark.asyncio
async def test_handle_ask_falls_back_extractively_when_answerer_fails() -> None:
    connection = connect(":memory:", load_vector_extension=False)
    connection.execute(
        "INSERT INTO reels(shortcode, url, title, summary) "
        "VALUES ('ONE', 'https://instagram.test/reel/ONE', 'Study routine', "
        "'Study daily.')"
    )
    connection.commit()
    message = Message("/ask study")

    def failing_answerer(system, user):
        raise RuntimeError("offline")

    context = SimpleNamespace(
        args=["study"],
        bot_data={
            "db": connection,
            "search": lambda db, query, limit: list(db.execute("SELECT * FROM reels")),
            "answerer": failing_answerer,
        },
    )

    await handle_ask(SimpleNamespace(message=message), context)

    text = message.replies[0][0]
    assert "[1] Study routine: Study daily." in text
    assert "Sources" in text


@pytest.mark.asyncio
async def test_handle_ask_without_query_or_results() -> None:
    connection = connect(":memory:", load_vector_extension=False)
    context = SimpleNamespace(
        args=[],
        bot_data={
            "db": connection,
            "search": lambda db, query, limit: [],
        },
    )
    empty = Message("/ask")
    await handle_ask(SimpleNamespace(message=empty), context)
    assert "Use /ask followed by a question" in empty.replies[0][0]

    missing = Message("unmatched")
    await handle_ask(SimpleNamespace(message=missing), context)
    assert "Nothing matched" in missing.replies[0][0]


def test_render_answer_escapes_html_and_limits_length() -> None:
    rendered = render_answer(
        "q",
        "<script>alert(1)</script>",
        [{"title": "A & B", "category": "career", "url": "https://x.test?a=1&b=2"}],
        provider="groq",
    )
    assert "&lt;script&gt;" in rendered
    assert "A &amp; B" in rendered
    assert "https://x.test?a=1&amp;b=2" in rendered


@pytest.mark.asyncio
async def test_llm_router_answer_uses_plain_text_completion() -> None:
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    connection.execute(
        "CREATE TABLE provider_state(provider TEXT PRIMARY KEY, "
        "cooldown_until TEXT, last_error TEXT)"
    )
    connection.execute(
        "CREATE TABLE provider_usage(provider TEXT, day TEXT, "
        "requests INTEGER NOT NULL DEFAULT 0, tokens INTEGER NOT NULL DEFAULT 0, "
        "attempts INTEGER NOT NULL DEFAULT 0, "
        "rate_limits INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(provider, day))"
    )

    class Provider:
        def __init__(self) -> None:
            self.kwargs = None

        async def complete(self, system, user, **kwargs):
            self.kwargs = kwargs
            return SimpleNamespace(
                text="Grounded answer [1].",
                model="m",
                prompt_tokens=4,
                completion_tokens=2,
            )

    provider = Provider()
    router = LLMRouter(
        connection,
        [("fake", provider, {"key": "secret", "limits": {}})],
    )
    answer, name = await router.answer("system", "user")
    assert answer == "Grounded answer [1]."
    assert name == "fake"
    assert provider.kwargs["json_mode"] == "none"
