"""Telegram list command handlers."""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from telegram import Update
from telegram.ext import ContextTypes

from reelbrain.db.reels import ReelsRepository
from reelbrain.scheduling.digest import DigestService

from .render import escape

PAGE_SIZE = 5


def _render(title: str, rows: list[sqlite3.Row]) -> str:
    if not rows:
        return f"<b>{title}</b>\n\nNothing to show."
    lines = [f"<b>{title}</b>", ""]
    for row in rows:
        lines.append(
            f"{row['id']}. <b>{escape(row['title'] or 'Untitled reel')}</b> "
            f"({escape(row['category'] or 'Uncategorized')})"
        )
    return "\n".join(lines)


def _limit(context: ContextTypes.DEFAULT_TYPE) -> int:
    try:
        value = int((getattr(context, "args", []) or ["5"])[0])
    except (TypeError, ValueError):
        return PAGE_SIZE
    return max(1, min(value, 50))


async def handle_recent(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.message is None:
        return
    rows = ReelsRepository(context.bot_data["db"]).list_recent(_limit(context))
    await update.message.reply_text(_render("Recent reels", rows), parse_mode="HTML")


async def handle_unseen(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.message is None:
        return
    rows = ReelsRepository(context.bot_data["db"]).list_unseen(_limit(context))
    await update.message.reply_text(_render("Never opened", rows), parse_mode="HTML")


async def handle_cat(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.message is None:
        return
    repository = ReelsRepository(context.bot_data["db"])
    args = getattr(context, "args", []) or []
    if args:
        rows = repository.list_by_category(args[0], _limit(context))
        await update.message.reply_text(
            _render(f"Category: {escape(args[0])}", rows), parse_mode="HTML"
        )
        return
    categories = context.bot_data["db"].execute(
        "SELECT category, COUNT(*) AS count FROM reels "
        "WHERE category IS NOT NULL GROUP BY category ORDER BY category"
    )
    lines = ["<b>Categories</b>", ""]
    lines.extend(f"{escape(row['category'])}: {row['count']}" for row in categories)
    await update.message.reply_text("\n".join(lines), parse_mode="HTML")


async def handle_due(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.message is None:
        return
    clock = context.bot_data.get("clock", lambda: datetime.now(UTC))
    timezone = ZoneInfo(context.bot_data.get("timezone", "Asia/Kolkata"))
    today = clock().astimezone(timezone).date()
    end = today + timedelta(days=14)
    rows = list(
        context.bot_data["db"].execute(
            "SELECT * FROM reels WHERE deadline IS NOT NULL "
            "AND deadline >= ? AND deadline <= ? "
            "AND status IN ('new', 'seen') ORDER BY deadline, id",
            (today.isoformat(), end.isoformat()),
        )
    )
    await update.message.reply_text(_render("Due soon", rows), parse_mode="HTML")


async def handle_digest(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.message is None:
        return
    service = DigestService(
        context.bot_data["db"],
        clock=context.bot_data.get("clock", lambda: datetime.now(UTC)),
        timezone=context.bot_data.get("timezone", "Asia/Kolkata"),
        bot_username=context.bot_data.get("bot_username")
        or getattr(getattr(context, "bot", None), "username", None),
    )

    async def send(text, **kwargs):
        await update.message.reply_text(text, **kwargs)

    await service.send(send)
