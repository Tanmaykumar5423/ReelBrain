from __future__ import annotations

import asyncio
from types import SimpleNamespace

from reelbrain.bot.app import build_application, help_command


def test_application_registers_start_and_help_commands() -> None:
    settings = SimpleNamespace(telegram_bot_token="test-token")

    application = build_application(settings, allowed_user_id=42)

    command_names = {
        command
        for group in application.handlers.values()
        for handler in group
        for command in getattr(handler, "commands", set())
    }
    assert command_names == {
        "start",
        "help",
        "find",
        "ask",
        "recent",
        "cat",
        "unseen",
        "due",
        "digest",
        "status",
        "video",
        "transcript",
        "bundle",
        "import",
        "retry",
        "delete",
        "export",
        "storage",
        "sync",
        "stats",
    }


def test_start_and_help_are_restricted_to_allowlisted_user() -> None:
    settings = SimpleNamespace(telegram_bot_token="test-token")

    application = build_application(settings, allowed_user_id=42)

    command_handlers = [
        handler
        for group in application.handlers.values()
        for handler in group
        if getattr(handler, "commands", None)
    ]
    assert all(handler.filters is not None for handler in command_handlers)


def test_help_lists_every_registered_user_command() -> None:
    replies: list[str] = []

    async def reply_text(text: str) -> None:
        replies.append(text)

    update = SimpleNamespace(message=SimpleNamespace(reply_text=reply_text))
    asyncio.run(help_command(update, SimpleNamespace()))

    assert len(replies) == 1
    for command in (
        "/start",
        "/find",
        "/ask",
        "/recent",
        "/cat",
        "/unseen",
        "/due",
        "/digest",
        "/status",
        "/video",
        "/transcript",
        "/bundle",
        "/retry",
        "/delete",
        "/import",
        "/export",
        "/storage",
        "/sync",
        "/stats",
        "/help",
    ):
        assert command in replies[0]
    assert "Send an Instagram or Facebook reel link" in replies[0]
