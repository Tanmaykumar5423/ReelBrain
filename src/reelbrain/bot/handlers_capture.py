"""Telegram handlers for capturing Instagram and Facebook reel URLs."""

from __future__ import annotations

import sqlite3

from telegram import Update
from telegram.ext import ContextTypes

from reelbrain.scheduling.reminders import ReminderScheduler
from reelbrain.scheduling.timing import TimingFlow
from reelbrain.urls import extract_reels


async def capture_message(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
) -> None:
    """Save all supported Instagram and Facebook URLs before acknowledging."""
    message = update.message
    if message is None or not message.text:
        return
    connection: sqlite3.Connection = context.bot_data["db"]
    pending = TimingFlow(
        connection,
        scheduler=ReminderScheduler(connection),
    ).pending_reel_id()
    if pending is not None:
        flow = TimingFlow(
            connection,
            scheduler=ReminderScheduler(connection),
        )
        if flow.accept_date(pending, message.text):
            await message.reply_text(
                "Thanks, I saved the date and scheduled reminders."
            )
            return
    reels = extract_reels(
        message.text,
        share_resolver=context.bot_data.get("share_resolver"),
    )
    if not reels:
        from .handlers_search import handle_search

        await handle_search(update, context)
        return

    created: list[str] = []
    duplicates: list[str] = []
    with connection:
        for reel in reels:
            existing = connection.execute(
                "SELECT id FROM reels WHERE shortcode = ?", (reel.shortcode,)
            ).fetchone()
            if existing is not None:
                duplicates.append(reel.shortcode)
                continue
            cursor = connection.execute(
                "INSERT INTO reels(shortcode, url, source, processing_state) "
                "VALUES (?, ?, 'telegram', 'pending')",
                (reel.shortcode, reel.canonical),
            )
            connection.execute(
                "INSERT INTO jobs(reel_id, priority) VALUES (?, 10)",
                (cursor.lastrowid,),
            )
            created.append(reel.shortcode)

    parts = []
    if created:
        parts.append(f"Saved {len(created)} reel" + ("s" if len(created) != 1 else ""))
    if duplicates:
        parts.append(
            f"{len(duplicates)} already saved" + ("s" if len(duplicates) != 1 else "")
        )
    await message.reply_text(". ".join(parts) + ".")
