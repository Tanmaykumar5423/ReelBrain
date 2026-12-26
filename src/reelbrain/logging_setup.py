"""Logging configuration with secret redaction."""

from __future__ import annotations

import logging
import os
import re
import sys
from collections.abc import Iterable
from logging.handlers import RotatingFileHandler
from pathlib import Path

REDACTED = "[REDACTED]"
TOKEN_PATTERN = re.compile(
    r"\b(?:"
    r"\d{6,12}:[A-Za-z0-9_-]{20,}|"
    r"(?:sk|gsk|AIza)[A-Za-z0-9_-]{16,}"
    r")\b"
)


class SecretRedactionFilter(logging.Filter):
    """Replace configured secret values and common token-shaped values."""

    def __init__(self, secrets: Iterable[str] = ()) -> None:
        super().__init__()
        configured = {secret for secret in secrets if secret}
        self._secrets = sorted(configured, key=len, reverse=True)

    def _redact(self, value: object) -> str:
        text = str(value)
        for secret in self._secrets:
            text = text.replace(secret, REDACTED)
        return TOKEN_PATTERN.sub(REDACTED, text)

    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = self._redact(record.msg)
        if record.args:
            if isinstance(record.args, dict):
                record.args = {
                    key: self._redact(value) for key, value in record.args.items()
                }
            else:
                record.args = tuple(self._redact(value) for value in record.args)
        return True


def setup_logging(
    log_level: str = "INFO",
    log_path: Path | str = Path("logs") / "reelbrain.log",
    secrets: Iterable[str] | None = None,
) -> logging.Logger:
    """Configure rotating file and console handlers and return the app logger."""
    secret_values = list(secrets or ())
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="backslashreplace")
    for env_name in (
        "TELEGRAM_BOT_TOKEN",
        "GROQ_API_KEY",
        "GEMINI_API_KEY",
        "OPENROUTER_API_KEY",
    ):
        value = os.getenv(env_name)
        if value:
            secret_values.append(value)

    logger = logging.getLogger("reelbrain")
    logger.setLevel(getattr(logging, log_level.upper(), logging.INFO))
    logger.propagate = False
    for handler in logger.handlers:
        logger.removeHandler(handler)
        handler.close()

    path = Path(log_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    formatter = logging.Formatter(
        "%(asctime)s %(levelname)s %(name)s %(message)s",
        datefmt="%Y-%m-%dT%H:%M:%S%z",
    )
    redactor = SecretRedactionFilter(secret_values)
    file_handler = RotatingFileHandler(
        path,
        maxBytes=5 * 1024 * 1024,
        backupCount=3,
        encoding="utf-8",
    )
    console_handler = logging.StreamHandler()
    for handler in (file_handler, console_handler):
        handler.setFormatter(formatter)
        handler.addFilter(redactor)
        logger.addHandler(handler)
    return logger
