"""Telegram handlers for search and paginated result lists."""

from __future__ import annotations

import json
import logging
import secrets
import sqlite3

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import ContextTypes

from reelbrain.db.kv import KVRepository
from reelbrain.qa import build_prompt, compact_source, extractive_answer
from reelbrain.search.hybrid import search as hybrid_search

from .render import render_answer, render_no_results, render_search_results

LOGGER = logging.getLogger(__name__)

PAGE_SIZE = 5
SESSION_TTL = 3600


def _markup(ids: list[int], *, session_key: str | None = None) -> InlineKeyboardMarkup:
    rows = [
        [
            InlineKeyboardButton(str(index), callback_data=f"open:{reel_id}")
            for index, reel_id in enumerate(ids, start=1)
        ]
    ]
    if session_key:
        rows.append([InlineKeyboardButton("More", callback_data=f"more:{session_key}")])
    return InlineKeyboardMarkup(rows)


def _search_rows(
    connection: sqlite3.Connection,
    query: str,
    context: ContextTypes.DEFAULT_TYPE,
    *,
    limit: int,
):
    search = context.bot_data.get("search", hybrid_search)
    return list(search(connection, query, limit=limit))


async def handle_more(
    callback_query, context: ContextTypes.DEFAULT_TYPE, key: str
) -> None:
    connection: sqlite3.Connection = context.bot_data["db"]
    payload = KVRepository(connection).get(key)
    if payload is None:
        await callback_query.answer("That search has expired. Please search again.")
        return
    state = json.loads(payload)
    offset = int(state["offset"])
    rows = _search_rows(
        connection, state["query"], context, limit=offset + PAGE_SIZE + 1
    )
    page = rows[offset : offset + PAGE_SIZE]
    if not page:
        await callback_query.answer("No more results.")
        return
    next_key = key if len(rows) > offset + PAGE_SIZE else None
    if next_key:
        KVRepository(connection).set(
            key,
            json.dumps({"query": state["query"], "offset": offset + PAGE_SIZE}),
            ttl_seconds=SESSION_TTL,
        )
    else:
        connection.execute("DELETE FROM kv WHERE key = ?", (key,))
        connection.commit()
    await callback_query.answer()
    await callback_query.edit_message_text(
        render_search_results(state["query"], page, total=len(rows)),
        parse_mode="HTML",
        reply_markup=_markup([int(row["id"]) for row in page], session_key=next_key),
    )


async def handle_search(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
) -> None:
    message = update.message
    if message is None:
        return
    query = (
        " ".join(getattr(context, "args", [])).strip() or (message.text or "").strip()
    )
    if not query:
        await message.reply_text("Use /find followed by a phrase to search your reels.")
        return
    connection: sqlite3.Connection = context.bot_data["db"]
    rows = _search_rows(connection, query, context, limit=PAGE_SIZE + 1)
    if not rows:
        await message.reply_text(render_no_results(query))
        return
    has_more = len(rows) > PAGE_SIZE
    page = rows[:PAGE_SIZE]
    session_key = None
    if has_more:
        session_key = "search:" + secrets.token_urlsafe(12)
        KVRepository(connection).set(
            session_key,
            json.dumps({"query": query, "offset": PAGE_SIZE}),
            ttl_seconds=SESSION_TTL,
        )
    await message.reply_text(
        render_search_results(query, page, total=len(rows)),
        parse_mode="HTML",
        reply_markup=_markup([int(row["id"]) for row in page], session_key=session_key),
    )


async def _generate_answer(
    question: str,
    rows: list[sqlite3.Row],
    context: ContextTypes.DEFAULT_TYPE,
) -> tuple[str, str | None]:
    system, user = build_prompt(question, rows)
    answerer = context.bot_data.get("answerer")
    if answerer is not None:
        try:
            result = answerer(system, user)
            if hasattr(result, "__await__"):
                result = await result
            if isinstance(result, tuple):
                return str(result[0]), (str(result[1]) if result[1] else None)
            return str(result), None
        except Exception:
            LOGGER.exception("Injected answerer failed; using extractive fallback")
            return extractive_answer(question, rows), None
    router = context.bot_data.get("llm_router")
    if router is not None:
        try:
            answer, provider = await router.answer(system, user)
            if str(answer).strip():
                return str(answer).strip(), provider
        except Exception:
            LOGGER.exception("LLM answer failed; using extractive fallback")
    return extractive_answer(question, rows), None


async def handle_ask(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
) -> None:
    """Answer a question from saved reels with numbered citations."""
    message = update.message
    if message is None:
        return
    question = (
        " ".join(getattr(context, "args", [])).strip() or (message.text or "").strip()
    )
    if not question or question.startswith("/"):
        await message.reply_text(
            "Use /ask followed by a question about your saved reels."
        )
        return
    connection: sqlite3.Connection = context.bot_data["db"]
    rows = _search_rows(connection, question, context, limit=5)
    if not rows:
        await message.reply_text(render_no_results(question))
        return
    answer, provider = await _generate_answer(question, rows, context)
    sources = [compact_source(row) for row in rows]
    open_ids = [int(row["id"]) for row in rows if row["id"] is not None]
    await message.reply_text(
        render_answer(question, answer, sources, provider=provider),
        parse_mode="HTML",
        reply_markup=_markup(open_ids) if open_ids else None,
    )
