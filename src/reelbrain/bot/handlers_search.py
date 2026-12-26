"""Telegram handlers for search and paginated result lists."""

from __future__ import annotations

import json
import secrets
import sqlite3

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import ContextTypes

from reelbrain.db.kv import KVRepository
from reelbrain.search.hybrid import search as hybrid_search

from .render import render_no_results, render_search_results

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
