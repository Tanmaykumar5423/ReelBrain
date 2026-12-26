from __future__ import annotations

from types import SimpleNamespace

import pytest
from telegram.error import BadRequest, RetryAfter

from reelbrain.notify import TelegramNotifier


class FakeBot:
    def __init__(self, errors=None) -> None:
        self.errors = list(errors or [])
        self.calls: list[dict] = []

    async def send_message(self, **kwargs):
        self.calls.append(kwargs)
        if self.errors:
            error = self.errors.pop(0)
            if error:
                raise error
        return SimpleNamespace(message_id=len(self.calls))


@pytest.mark.asyncio
async def test_parse_error_resends_without_html_parse_mode() -> None:
    bot = FakeBot([BadRequest("Can't parse entities: unsupported start tag")])
    notifier = TelegramNotifier(bot)

    result = await notifier.send(
        42, "<b>Saved</b> &amp; ready", reply_markup={"inline_keyboard": []}
    )

    assert result.message_id == 2
    assert bot.calls[0]["parse_mode"] == "HTML"
    assert "parse_mode" not in bot.calls[1]
    assert bot.calls[1]["text"] == "Saved & ready"
    assert bot.calls[1]["reply_markup"] == {"inline_keyboard": []}


@pytest.mark.asyncio
async def test_plain_text_fallback_preserves_literal_angle_brackets() -> None:
    bot = FakeBot([BadRequest("can't parse entities")])
    notifier = TelegramNotifier(bot)

    await notifier.send(42, "1 < 2 and <b>ready</b>")

    assert bot.calls[1]["text"] == "1 < 2 and ready"


@pytest.mark.asyncio
async def test_rate_limit_waits_then_retries() -> None:
    bot = FakeBot([RetryAfter(3), None])
    waits: list[float] = []

    async def sleeper(seconds: float) -> None:
        waits.append(seconds)

    notifier = TelegramNotifier(bot, sleeper=sleeper)

    await notifier.send(42, "hello")

    assert waits == [3]
    assert len(bot.calls) == 2
