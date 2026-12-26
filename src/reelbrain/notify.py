"""Telegram Bot API notification delivery."""

from __future__ import annotations

import html
import re
from collections.abc import Awaitable, Callable, Mapping
from typing import Any

from telegram.error import BadRequest, RetryAfter

_TAG_RE = re.compile(
    r"</?(?:b|strong|i|em|u|ins|s|strike|del|span|a|code|pre|tg-spoiler)"
    r"(?:\s[^>]*)?>",
    re.IGNORECASE,
)


def _plain_text(text: str) -> str:
    return html.unescape(_TAG_RE.sub("", text))


class TelegramNotifier:
    def __init__(
        self,
        bot: Any,
        *,
        sleeper: Callable[[float], Awaitable[None]] | None = None,
        max_rate_limit_retries: int = 3,
    ) -> None:
        self.bot = bot
        self.sleeper = sleeper or self._default_sleeper
        self.max_rate_limit_retries = max_rate_limit_retries

    async def send(
        self,
        chat_id: int,
        text: str,
        *,
        reply_markup: Mapping[str, Any] | None = None,
    ) -> Any:
        payload: dict[str, Any] = {
            "chat_id": chat_id,
            "text": text,
            "parse_mode": "HTML",
        }
        if reply_markup is not None:
            payload["reply_markup"] = reply_markup

        rate_limit_attempts = 0
        while True:
            try:
                return await self.bot.send_message(**payload)
            except BadRequest as error:
                message = str(error).lower()
                if (
                    "parse_mode" not in payload
                    or "parse" not in message
                    and "entit" not in message
                ):
                    raise
                payload.pop("parse_mode")
                payload["text"] = _plain_text(text)
            except RetryAfter as error:
                if rate_limit_attempts >= self.max_rate_limit_retries:
                    raise
                rate_limit_attempts += 1
                await self.sleeper(float(error.retry_after))

    @staticmethod
    async def _default_sleeper(seconds: float) -> None:
        import asyncio

        await asyncio.sleep(seconds)
