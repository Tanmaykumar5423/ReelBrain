"""Telegram update authorization."""

from __future__ import annotations

from telegram import Update
from telegram.ext import filters


def is_allowed_update(update: Update, allowed_user_id: int) -> bool:
    """Return whether an update came from the configured single user."""
    user = update.effective_user
    return user is not None and user.id == allowed_user_id


class AllowlistFilter(filters.BaseFilter):
    """Message filter for the configured Telegram user."""

    def __init__(self, allowed_user_id: int) -> None:
        super().__init__(name="allowlist")
        self.allowed_user_id = allowed_user_id

    def filter(self, message: object) -> bool:
        user = getattr(message, "from_user", None)
        return user is not None and user.id == self.allowed_user_id
