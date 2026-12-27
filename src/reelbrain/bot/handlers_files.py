"""Telegram handlers for saved video, transcript, and bundle files."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Any

from telegram import Update
from telegram.ext import ContextTypes

from reelbrain.artifacts import (
    find_transcript,
    find_transcript_metadata,
    find_video,
    resolve_reel_token,
)
from reelbrain.export import build_zip

MAX_FILE_BYTES = 50 * 1024 * 1024


def _data_dir(context: ContextTypes.DEFAULT_TYPE) -> Path:
    raw = context.bot_data.get("data_dir")
    if raw:
        return Path(raw)
    db_path = context.bot_data.get("db_path")
    if db_path:
        return Path(db_path).parent
    return Path("data")


def _first_arg(context: ContextTypes.DEFAULT_TYPE) -> str:
    args = getattr(context, "args", None) or []
    return str(args[0]).strip() if args else ""


def _reel_row(context: ContextTypes.DEFAULT_TYPE, token: str):
    connection = context.bot_data.get("db")
    if connection is None:
        return None
    return resolve_reel_token(connection, token)


def _row_metadata(row: Any) -> bytes:
    payload = dict(row) if hasattr(row, "keys") else {}
    return (
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True, default=str)
        + "\n"
    ).encode("utf-8")


async def handle_video(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Send the persisted video file for a reel."""
    message = update.message
    if message is None:
        return
    token = _first_arg(context)
    if not token:
        await message.reply_text("Usage: /video <id>")
        return
    row = _reel_row(context, token)
    if row is None:
        await message.reply_text("No reel with that id.")
        return
    path = find_video(_data_dir(context), str(row["shortcode"]))
    if path is None:
        await message.reply_text("No saved video for that reel.")
        return
    if path.stat().st_size > MAX_FILE_BYTES:
        await message.reply_text("Video is over 50 MB; send refused.")
        return
    await message.reply_document(
        document=str(path), filename=path.name, supports_streaming=True
    )


async def handle_transcript(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Send the persisted transcript text file for a reel."""
    message = update.message
    if message is None:
        return
    token = _first_arg(context)
    if not token:
        await message.reply_text("Usage: /transcript <id>")
        return
    row = _reel_row(context, token)
    if row is None:
        await message.reply_text("No reel with that id.")
        return
    path = find_transcript(_data_dir(context), str(row["shortcode"]))
    if path is None:
        await message.reply_text("No saved transcript for that reel.")
        return
    await message.reply_document(document=str(path), filename=path.name)


async def handle_bundle(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Send a ZIP bundle of saved video, transcript, and metadata for a reel."""
    message = update.message
    if message is None:
        return
    token = _first_arg(context)
    if not token:
        await message.reply_text("Usage: /bundle <id>")
        return
    row = _reel_row(context, token)
    if row is None:
        await message.reply_text("No reel with that id.")
        return
    data_dir = _data_dir(context)
    shortcode = str(row["shortcode"])
    video = find_video(data_dir, shortcode)
    transcript = find_transcript(data_dir, shortcode)
    metadata = find_transcript_metadata(data_dir, shortcode)
    if video is None and transcript is None and metadata is None:
        await message.reply_text("No saved video or transcript for that reel.")
        return
    entries: list[tuple[str, bytes]] = []
    if transcript is not None:
        entries.append(("transcript.txt", transcript.read_bytes()))
    if metadata is not None:
        entries.append(("transcript.json", metadata.read_bytes()))
        entries.append(("reel.json", _row_metadata(row)))
    else:
        entries.append(("reel.json", _row_metadata(row)))
    if video is not None:
        entries.append((f"video{video.suffix}", video.read_bytes()))
    filename = f"reelbrain-{shortcode}-bundle.zip"
    payload = build_zip(entries)
    if len(payload) > MAX_FILE_BYTES:
        await message.reply_text("Bundle is over 50 MB; send refused.")
        return
    with tempfile.TemporaryDirectory(prefix="reelbrain-bundle-") as directory:
        target = Path(directory) / filename
        target.write_bytes(payload)
        await message.reply_document(document=str(target), filename=filename)
