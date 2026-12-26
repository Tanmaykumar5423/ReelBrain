"""Telegram callback query dispatch."""

from __future__ import annotations

import sqlite3

from telegram import Update
from telegram.ext import ContextTypes

from reelbrain.scheduling.reminders import ReminderScheduler
from reelbrain.scheduling.timing import TimingFlow

from .auth import is_allowed_update
from .handlers_search import handle_more
from .render import render_card

STALE_CALLBACK = "That's no longer available"
STATUS_VALUES = {"seen": "seen", "done": "done", "arch": "archived"}


def _record(connection: sqlite3.Connection, reel_id: int) -> sqlite3.Row | None:
    return connection.execute("SELECT * FROM reels WHERE id = ?", (reel_id,)).fetchone()


async def handle_callback(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
) -> None:
    """Apply a callback action, safely ignoring malformed or stale callbacks."""
    query = update.callback_query
    if query is None or not query.data:
        return
    allowed_user_id = context.bot_data.get("allowed_user_id")
    if allowed_user_id is not None and not is_allowed_update(update, allowed_user_id):
        return
    parts = query.data.split(":")
    action = parts[0]
    if action == "more" and len(parts) >= 2:
        await handle_more(query, context, ":".join(parts[1:]))
        return
    expected_parts = {
        "done": 2,
        "snz": 2,
        "open": 2,
        "rty": 2,
        "del": 2,
        "delc": 2,
        "delx": 2,
        "cat": 2,
        "set": 3,
        "st": 3,
        "tim": 3,
    }
    if action in expected_parts and len(parts) != expected_parts[action]:
        await query.answer(STALE_CALLBACK)
        return
    connection: sqlite3.Connection = context.bot_data["db"]
    try:
        reel_id = int(parts[1])
    except (IndexError, ValueError):
        await query.answer(STALE_CALLBACK)
        return

    if action == "snz":
        reminder = connection.execute(
            "SELECT reel_id FROM reminders WHERE id=?", (reel_id,)
        ).fetchone()
        if reminder is None:
            await query.answer(STALE_CALLBACK)
            return
        scheduler_kwargs = {}
        if context.bot_data.get("clock") is not None:
            scheduler_kwargs["clock"] = context.bot_data["clock"]
        try:
            ReminderScheduler(connection, **scheduler_kwargs).snooze(reel_id)
        except ValueError:
            await query.answer(STALE_CALLBACK)
            return
        reel_id = reminder["reel_id"]
    elif action == "tim":
        if _record(connection, reel_id) is None:
            await query.answer(STALE_CALLBACK)
            return
        timing_kwargs = {}
        if context.bot_data.get("clock") is not None:
            timing_kwargs["clock"] = context.bot_data["clock"]
        timing = TimingFlow(
            connection,
            scheduler=ReminderScheduler(connection, **timing_kwargs),
        )
        if parts[2] == "diff":
            timing.begin_different_date(reel_id)
        elif parts[2] in {"week", "month", "none"}:
            timing.answer(reel_id, parts[2])
        else:
            await query.answer(STALE_CALLBACK)
            return

    row = _record(connection, reel_id)
    if row is None:
        await query.answer(STALE_CALLBACK)
        return

    if action == "done":
        connection.execute("UPDATE reels SET status='done' WHERE id=?", (reel_id,))
        connection.execute(
            "UPDATE reminders SET cancelled=1 WHERE reel_id=? AND sent_at IS NULL",
            (reel_id,),
        )
        connection.commit()
    elif action == "cat":
        await query.answer()
        await query.edit_message_text("Choose a category:")
        return
    elif action == "set" and parts[2]:
        connection.execute(
            "UPDATE reels SET category = ?, category_overridden = 1 WHERE id = ?",
            (parts[2], reel_id),
        )
        connection.commit()
    elif action == "st" and len(parts) == 3 and parts[2] in STATUS_VALUES:
        status = STATUS_VALUES[parts[2]]
        connection.execute(
            "UPDATE reels SET status = ? WHERE id = ?", (status, reel_id)
        )
        if status in {"done", "archived"}:
            connection.execute(
                "UPDATE reminders SET cancelled = 1 "
                "WHERE reel_id = ? AND sent_at IS NULL",
                (reel_id,),
            )
        connection.commit()
    elif action == "del":
        await query.answer()
        await query.edit_message_text(
            "Delete this reel? Confirm with the delete button."
        )
        return
    elif action == "delc":
        connection.execute("DELETE FROM reels WHERE id = ?", (reel_id,))
        connection.commit()
        await query.answer("Deleted")
        await query.edit_message_text("Deleted.")
        return
    elif action == "delx":
        await query.answer("Cancelled")
        await query.edit_message_text("Delete cancelled.")
        return
    elif action == "rty":
        connection.execute(
            "INSERT INTO jobs(reel_id, priority) VALUES (?, 10)", (reel_id,)
        )
        connection.commit()
    elif action == "open":
        if row["status"] == "new":
            connection.execute(
                "UPDATE reels SET status = 'seen', last_surfaced_at = "
                "strftime('%Y-%m-%dT%H:%M:%SZ', 'now') WHERE id = ?",
                (reel_id,),
            )
            connection.commit()
            row = _record(connection, reel_id)
    elif action == "snz":
        pass
    elif action == "tim":
        pass
    else:
        await query.answer(STALE_CALLBACK)
        return

    row = _record(connection, reel_id)
    if row is None:
        await query.answer(STALE_CALLBACK)
        return
    await query.answer()
    await query.edit_message_text(render_card(dict(row)))
