from __future__ import annotations

from types import SimpleNamespace

from reelbrain.bot.auth import is_allowed_update


def test_non_allowed_message_and_callback_are_rejected() -> None:
    message_update = SimpleNamespace(
        effective_user=SimpleNamespace(id=99),
        message=SimpleNamespace(),
        callback_query=None,
    )
    callback_update = SimpleNamespace(
        effective_user=SimpleNamespace(id=99),
        message=None,
        callback_query=SimpleNamespace(),
    )

    assert not is_allowed_update(message_update, 42)
    assert not is_allowed_update(callback_update, 42)


def test_allowed_user_is_accepted() -> None:
    update = SimpleNamespace(effective_user=SimpleNamespace(id=42))

    assert is_allowed_update(update, 42)
