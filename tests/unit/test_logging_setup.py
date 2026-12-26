from __future__ import annotations

import logging

from reelbrain.logging_setup import setup_logging


def test_logs_redact_configured_secret(tmp_path) -> None:
    log_path = tmp_path / "reelbrain.log"
    logger = setup_logging(log_path=log_path, secrets=["secret-api-key"])

    logger.info("provider response secret-api-key")

    for handler in logger.handlers:
        handler.flush()
    content = log_path.read_text(encoding="utf-8")
    assert "secret-api-key" not in content
    assert "[REDACTED]" in content


def test_logs_redact_telegram_token_shape(tmp_path) -> None:
    log_path = tmp_path / "reelbrain.log"
    logger = setup_logging(log_path=log_path)

    logger.warning("token=%s", "123456:abcdefghijklmnopqrstuvwxyz")

    for handler in logger.handlers:
        handler.flush()
    assert "123456:abcdefghijklmnopqrstuvwxyz" not in log_path.read_text(
        encoding="utf-8"
    )
    logging.getLogger("reelbrain").handlers.clear()
