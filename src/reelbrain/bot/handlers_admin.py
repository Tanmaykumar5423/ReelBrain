"""Administrative handlers used by import progress reporting."""

from __future__ import annotations

import asyncio
import inspect
import sqlite3
import tempfile
import uuid
import zipfile
from datetime import date
from pathlib import Path

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.error import TelegramError
from telegram.ext import ContextTypes

from reelbrain.bot.render import render_status
from reelbrain.export import EXPORT_FORMAT_ALIASES, export_bytes
from reelbrain.heartbeat import format_heartbeat_status, heartbeat_status
from reelbrain.importer import import_path, import_progress
from reelbrain.lightrag.service import summarize_sync
from reelbrain.storage import collect_storage, render_storage

MAX_DOCUMENT_BYTES = 20 * 1024 * 1024
MAX_EXPORT_BYTES = 50 * 1024 * 1024


async def handle_import(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    del context
    if update.message is not None:
        await update.message.reply_text(
            "Send a JSON, HTML, or ZIP export containing Instagram or Facebook "
            "reel URLs as a document, or run `python -m reelbrain import <path>` "
            "in the CLI."
        )


async def handle_status(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.message is None:
        return
    batch_id = context.bot_data.get("import_batch_id")
    latest = None
    if batch_id is None:
        latest = (
            context.bot_data["db"]
            .execute(
                "SELECT import_batch FROM reels WHERE import_batch IS NOT NULL "
                "ORDER BY id DESC LIMIT 1"
            )
            .fetchone()
        )
    progress = import_progress(
        context.bot_data["db"], batch_id or (latest["import_batch"] if latest else None)
    )
    db = context.bot_data["db"]
    queue = db.execute("SELECT status, COUNT(*) n FROM jobs GROUP BY status").fetchall()
    counts = {row["status"]: row["n"] for row in queue}
    last = db.execute("SELECT MAX(processed_at) FROM reels").fetchone()[0]
    total, partial = db.execute(
        "SELECT COUNT(*), SUM(processing_state='partial') FROM reels"
    ).fetchone()
    text = render_status(
        counts.get("queued", 0),
        counts.get("running", 0),
        counts.get("failed", 0),
        last,
        total,
        partial or 0,
    )
    today = date.today().isoformat()
    health = db.execute(
        "SELECT provider, requests FROM provider_usage WHERE day=? ORDER BY provider",
        (today,),
    ).fetchall()
    state = db.execute(
        "SELECT provider, cooldown_until FROM provider_state ORDER BY provider"
    ).fetchall()
    status = {row["provider"]: row["cooldown_until"] for row in state}
    text += "\n\n<b>AI providers</b>"
    for provider in ("groq", "gemini", "openrouter", "ollama"):
        cooldown = status.get(provider)
        requests = next(
            (row["requests"] for row in health if row["provider"] == provider), 0
        )
        provider_state = f"cooling down until {cooldown}" if cooldown else "ok"
        text += f"\n{provider.title()}: {provider_state}"
        if requests:
            text += f" · {requests} requests today"
    alert_after = float(context.bot_data.get("heartbeat_alert_after_s", 300))
    heartbeat = heartbeat_status(db, alert_after_s=alert_after)
    text += "\n\n" + format_heartbeat_status(heartbeat)
    if progress.total:
        text += (
            f"\n\nImport progress: {progress.complete}/{progress.total} complete "
            f"({progress.complete} complete, {progress.total} total), "
            f"{progress.queued} queued, "
            f"{progress.running} running, {progress.failed} failed"
        )
    await update.message.reply_text(text, parse_mode="HTML")


async def handle_retry(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message = update.message
    if message is None:
        return
    try:
        reel_id = int((context.args or [""])[0])
    except (ValueError, IndexError):
        await message.reply_text("Usage: /retry <id>")
        return
    db = context.bot_data["db"]
    if db.execute("SELECT 1 FROM reels WHERE id=?", (reel_id,)).fetchone() is None:
        await message.reply_text("No reel with that id.")
        return
    db.execute("INSERT INTO jobs(reel_id, priority) VALUES (?, 10)", (reel_id,))
    db.commit()
    await message.reply_text(f"Queued reel {reel_id} for retry.")


async def handle_delete(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message = update.message
    if message is None:
        return
    try:
        reel_id = int((context.args or [""])[0])
    except (ValueError, IndexError):
        await message.reply_text("Usage: /delete <id>")
        return
    if (
        context.bot_data["db"]
        .execute("SELECT 1 FROM reels WHERE id=?", (reel_id,))
        .fetchone()
        is None
    ):
        await message.reply_text("No reel with that id.")
        return
    keyboard = InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("Yes, delete", callback_data=f"delc:{reel_id}"),
                InlineKeyboardButton("Cancel", callback_data=f"delx:{reel_id}"),
            ]
        ]
    )
    await message.reply_text("Delete this reel permanently?", reply_markup=keyboard)


async def handle_export(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message = update.message
    if message is None:
        return
    args = getattr(context, "args", None) or []
    fmt = str(args[0]).strip().lower() if args else ""
    if fmt and fmt not in {"db", "sqlite", "database"}:
        if fmt not in EXPORT_FORMAT_ALIASES:
            await message.reply_text("Usage: /export [db|json|csv|ics|md]")
            return
        try:
            filename, payload = export_bytes(context.bot_data["db"], fmt)
        except ValueError:
            await message.reply_text("Usage: /export [db|json|csv|ics|md]")
            return
        if len(payload) > MAX_EXPORT_BYTES:
            await message.reply_text("Export is over 50 MB; export refused.")
            return
        with tempfile.TemporaryDirectory(prefix="reelbrain-export-") as directory:
            export_path = Path(directory) / filename
            export_path.write_bytes(payload)
            await message.reply_document(document=str(export_path), filename=filename)
        return
    db_path = Path(context.bot_data["db_path"])
    if not db_path.exists():
        await message.reply_text("Database export is not available.")
        return
    with tempfile.TemporaryDirectory(prefix="reelbrain-export-") as directory:
        export_path = Path(directory) / "reelbrain.db"
        target = sqlite3.connect(export_path)
        try:
            context.bot_data["db"].backup(target)
        finally:
            target.close()
        if export_path.stat().st_size > MAX_EXPORT_BYTES:
            await message.reply_text("Database is over 50 MB; export refused.")
            return
        await message.reply_document(document=str(export_path), filename="reelbrain.db")


async def handle_storage(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Report local disk usage for videos, transcripts, backups, and logs."""
    message = update.message
    if message is None:
        return
    data_dir = context.bot_data.get("data_dir")
    if data_dir is None:
        db_path = context.bot_data.get("db_path")
        data_dir = Path(db_path).parent if db_path else Path("data")
    report = collect_storage(data_dir)
    await message.reply_text(render_storage(report), parse_mode="HTML")


async def handle_sync(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Run an incremental or full LightRAG sync on demand."""
    message = update.message
    if message is None:
        return
    sync_fn = context.bot_data.get("lightrag_sync")
    if sync_fn is None:
        await message.reply_text(
            "LightRAG sync is not enabled. Enable lightrag in config.yaml "
            "and start the local LightRAG server."
        )
        return
    args = [str(arg).strip().lower() for arg in (getattr(context, "args", None) or [])]
    full = any(arg in {"full", "--full", "rebuild"} for arg in args)
    try:
        result = await asyncio.to_thread(sync_fn, full=full)
        if inspect.isawaitable(result):
            result = await result
    except Exception as error:
        await message.reply_text(f"LightRAG sync failed: {error}")
        return
    if isinstance(result, str):
        summary = result.strip() or "Sync finished."
    elif isinstance(result, list):
        summary = summarize_sync(result, dry_run=False)
    else:
        summary = "Sync finished."
    prefix = "Full LightRAG sync" if full else "LightRAG sync"
    reply = f"{prefix} complete.\n{summary}"
    if len(reply) > 4000:
        reply = reply[:3999] + "…"
    await message.reply_text(reply)


async def handle_stats(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.message is None:
        return
    db = context.bot_data["db"]
    rows = db.execute(
        "SELECT COALESCE(category,'uncategorized') category, COUNT(*) n "
        "FROM reels GROUP BY category ORDER BY category"
    ).fetchall()
    body = (
        "\n".join(f"{row['category']}: {row['n']}" for row in rows) or "No saved reels."
    )
    await update.message.reply_text(
        f"Saved reels: {sum(row['n'] for row in rows)}\n{body}"
    )


async def handle_document(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message = update.message
    document = getattr(message, "document", None) if message else None
    if message is None or document is None:
        return
    if (document.file_size or 0) > MAX_DOCUMENT_BYTES:
        await message.reply_text("This file is over 20 MB. Please use the CLI import.")
        return
    file_name = Path(document.file_name or "reelbrain-export.json").name
    directory = Path(context.bot_data.get("import_dir", tempfile.gettempdir()))
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / f"reelbrain-import-{uuid.uuid4().hex}-{file_name}"
    batch_id = uuid.uuid4().hex
    context.bot_data["import_batch_id"] = batch_id
    progress_message = None
    try:
        telegram_file = await document.get_file()
        await telegram_file.download_to_drive(custom_path=str(target))
        if target.stat().st_size > MAX_DOCUMENT_BYTES:
            await message.reply_text(
                "This file is over 20 MB. Please use the CLI import."
            )
            return
        progress_message = await message.reply_text("Importing… 0 complete.")
        task = asyncio.create_task(
            asyncio.to_thread(
                import_path,
                target,
                context.bot_data["db"],
                batch_id=batch_id,
            )
        )
        while not task.done():
            await asyncio.wait({task}, timeout=30)
            if task.done():
                break
            progress = import_progress(context.bot_data["db"], batch_id)
            await progress_message.edit_text(
                f"Importing… {progress.complete}/{progress.total} complete."
            )
        try:
            result = await task
        except (
            OSError,
            ValueError,
            RuntimeError,
            sqlite3.Error,
            TelegramError,
            zipfile.BadZipFile,
        ) as error:
            await progress_message.edit_text(f"Import failed: {error}")
            return
        progress = import_progress(context.bot_data["db"], result.batch_id)
        await progress_message.edit_text(
            f"{result.message} {progress.complete}/{progress.total} complete."
        )
    except (
        OSError,
        ValueError,
        RuntimeError,
        sqlite3.Error,
        TelegramError,
        zipfile.BadZipFile,
    ) as error:
        if progress_message is not None:
            await progress_message.edit_text(f"Import failed: {error}")
        else:
            await message.reply_text(f"Import failed: {error}")
    finally:
        target.unlink(missing_ok=True)
