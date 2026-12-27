"""Telegram handlers for capturing Instagram and Facebook reel URLs."""

from __future__ import annotations

import asyncio
import sqlite3
import uuid

from telegram import Update
from telegram.ext import ContextTypes

from reelbrain.importer import import_progress
from reelbrain.scheduling.reminders import ReminderScheduler
from reelbrain.scheduling.timing import TimingFlow
from reelbrain.urls import extract_reels

BATCH_PROGRESS_INTERVAL_S = 5.0
BATCH_PROGRESS_MAX_POLLS = 360


def batch_progress_text(base: str, progress) -> str:
    """Format progress for a Telegram batch of links."""
    lines = [base, f"Progress: {progress.complete}/{progress.total} complete"]
    details: list[str] = []
    if progress.running:
        details.append(f"{progress.running} running")
    if progress.queued:
        details.append(f"{progress.queued} queued")
    if progress.failed:
        details.append(f"{progress.failed} failed")
    if details:
        lines.append(", ".join(details))
    return "\n".join(lines)


async def follow_batch_progress(
    message,
    connection: sqlite3.Connection,
    batch_id: str,
    base_text: str,
    *,
    interval: float = BATCH_PROGRESS_INTERVAL_S,
    max_polls: int = BATCH_PROGRESS_MAX_POLLS,
) -> None:
    """Edit the capture acknowledgement with processing progress until done."""
    try:
        for _ in range(max_polls):
            await asyncio.sleep(interval)
            progress = import_progress(connection, batch_id)
            if progress.total == 0:
                return
            text = batch_progress_text(base_text, progress)
            try:
                await message.edit_text(text)
            except Exception:
                return
            if progress.complete + progress.failed >= progress.total:
                return
    except asyncio.CancelledError:
        return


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

    unique_reels = list({reel.shortcode: reel for reel in reels}.values())
    batch_id = uuid.uuid4().hex if len(unique_reels) > 1 else None
    created: list[str] = []
    duplicates: list[str] = []
    with connection:
        for reel in unique_reels:
            existing = connection.execute(
                "SELECT id FROM reels WHERE shortcode = ?", (reel.shortcode,)
            ).fetchone()
            if existing is not None:
                duplicates.append(reel.shortcode)
                continue
            cursor = connection.execute(
                "INSERT INTO reels(shortcode, url, source, processing_state, "
                "import_batch) VALUES (?, ?, 'telegram', 'pending', ?)",
                (reel.shortcode, reel.canonical, batch_id),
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
    base_text = ". ".join(parts) + "."
    await message.reply_text(base_text)
    if batch_id and created:
        context.bot_data["import_batch_id"] = batch_id
        if hasattr(message, "edit_text"):
            asyncio.create_task(
                follow_batch_progress(message, connection, batch_id, base_text)
            )
