"""Telegram application construction."""

from __future__ import annotations

from typing import Any

from telegram import Update
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from .auth import AllowlistFilter
from .callbacks import handle_callback
from .handlers_admin import (
    handle_delete,
    handle_document,
    handle_export,
    handle_import,
    handle_retry,
    handle_stats,
    handle_status,
    handle_storage,
    handle_sync,
)
from .handlers_capture import capture_message
from .handlers_files import handle_bundle, handle_transcript, handle_video
from .handlers_lists import (
    handle_cat,
    handle_digest,
    handle_due,
    handle_recent,
    handle_unseen,
)
from .handlers_search import handle_ask, handle_search
from .render import render_card


async def start_command(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
) -> None:
    """Explain that the bot is ready."""
    if update.message is not None:
        args = getattr(context, "args", []) or []
        payload = args[0] if args else ""
        if payload.startswith("r") and payload[1:].isdigit():
            connection = context.bot_data.get("db")
            if connection is not None:
                row = connection.execute(
                    "SELECT * FROM reels WHERE id = ?", (int(payload[1:]),)
                ).fetchone()
                if row is not None:
                    if row["status"] == "new":
                        connection.execute(
                            "UPDATE reels SET status = 'seen', last_surfaced_at = "
                            "strftime('%Y-%m-%dT%H:%M:%SZ', 'now') WHERE id = ?",
                            (int(payload[1:]),),
                        )
                        connection.commit()
                        row = connection.execute(
                            "SELECT * FROM reels WHERE id = ?", (int(payload[1:]),)
                        ).fetchone()
                    await update.message.reply_text(
                        render_card(dict(row)), parse_mode="HTML"
                    )
                    return
        await update.message.reply_text(
            "ReelBrain is running. Send me an Instagram or Facebook reel link "
            "to save it."
        )


async def help_command(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
) -> None:
    """Show the currently available bot commands."""
    del context
    if update.message is not None:
        await update.message.reply_text(
            "Available commands:\n"
            "/start - check that ReelBrain is running\n"
            "/find <query> - search reels (cat:, status:, since: filters)\n"
            "/ask <question> - answer from saved reels with citations\n"
            "/recent [n] - latest reels\n"
            "/cat <key> - reels in a category\n"
            "/unseen - reels not opened yet\n"
            "/due - deadlines in the next 14 days\n"
            "/digest - weekly digest\n"
            "/status - queue, import, provider, and worker heartbeat status\n"
            "/video <id> - send the saved video file\n"
            "/transcript <id> - send the saved transcript file\n"
            "/bundle <id> - download video, transcript, and metadata as ZIP\n"
            "/retry <id> - reprocess a reel\n"
            "/delete <id> - delete a reel (asks to confirm)\n"
            "/import - import instructions and export upload\n"
            "/export [db|json|csv|ics|md] - backup or library export\n"
            "/storage - disk usage of saved data\n"
            "/sync [full] - sync reels to LightRAG now\n"
            "/stats - saved reels by category\n"
            "/help - show this help\n\n"
            "Send an Instagram or Facebook reel link to save it, or any other "
            "text to search."
        )


def build_application(
    settings: Any,
    *,
    allowed_user_id: int | None = None,
    connection: Any | None = None,
    post_init=None,
) -> Application:
    """Build the Telegram application without starting polling."""
    token = settings.telegram_bot_token
    user_id = (
        settings.allowed_telegram_user_id
        if allowed_user_id is None
        else allowed_user_id
    )
    allowlist = AllowlistFilter(user_id)
    application = Application.builder().token(token).post_init(post_init).build()
    application.bot_data["allowed_user_id"] = user_id
    if hasattr(settings, "timezone"):
        application.bot_data["timezone"] = settings.timezone
    if connection is not None:
        application.bot_data["db"] = connection
    application.add_handler(CommandHandler("start", start_command, filters=allowlist))
    application.add_handler(CommandHandler("help", help_command, filters=allowlist))
    application.add_handler(CommandHandler("find", handle_search, filters=allowlist))
    application.add_handler(CommandHandler("ask", handle_ask, filters=allowlist))
    application.add_handler(CommandHandler("recent", handle_recent, filters=allowlist))
    application.add_handler(CommandHandler("cat", handle_cat, filters=allowlist))
    application.add_handler(CommandHandler("unseen", handle_unseen, filters=allowlist))
    application.add_handler(CommandHandler("due", handle_due, filters=allowlist))
    application.add_handler(CommandHandler("digest", handle_digest, filters=allowlist))
    application.add_handler(CommandHandler("status", handle_status, filters=allowlist))
    application.add_handler(CommandHandler("video", handle_video, filters=allowlist))
    application.add_handler(
        CommandHandler("transcript", handle_transcript, filters=allowlist)
    )
    application.add_handler(CommandHandler("bundle", handle_bundle, filters=allowlist))
    application.add_handler(CommandHandler("retry", handle_retry, filters=allowlist))
    application.add_handler(CommandHandler("delete", handle_delete, filters=allowlist))
    application.add_handler(CommandHandler("export", handle_export, filters=allowlist))
    application.add_handler(
        CommandHandler("storage", handle_storage, filters=allowlist)
    )
    application.add_handler(CommandHandler("sync", handle_sync, filters=allowlist))
    application.add_handler(CommandHandler("stats", handle_stats, filters=allowlist))
    application.add_handler(CommandHandler("import", handle_import, filters=allowlist))
    application.add_handler(
        MessageHandler(filters.Document.ALL & allowlist, handle_document)
    )
    application.add_handler(
        MessageHandler(filters.TEXT & ~filters.COMMAND & allowlist, capture_message)
    )
    application.add_handler(CallbackQueryHandler(handle_callback))
    return application
