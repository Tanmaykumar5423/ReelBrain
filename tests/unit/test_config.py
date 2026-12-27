from __future__ import annotations

from pathlib import Path

import pytest

from reelbrain.config import ConfigError, load_config


def _config_path() -> Path:
    return Path(__file__).parents[2] / "config.yaml"


def test_load_config_reads_env_and_yaml(monkeypatch, tmp_path) -> None:
    env_path = tmp_path / ".env"
    env_path.write_text(
        "TELEGRAM_BOT_TOKEN=123456:abcdefghijklmnopqrstuvwxyz\n"
        "ALLOWED_TELEGRAM_USER_ID=42\n",
        encoding="utf-8",
    )
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    monkeypatch.delenv("ALLOWED_TELEGRAM_USER_ID", raising=False)

    settings = load_config(_config_path(), env_path)

    assert settings.allowed_telegram_user_id == 42
    assert settings.telegram_bot_token.startswith("123456:")
    assert settings.transcribe.provider == "groq"


def test_default_config_has_working_order_and_reasoning_overrides(
    monkeypatch, tmp_path
) -> None:
    env_path = tmp_path / ".env"
    env_path.write_text(
        "TELEGRAM_BOT_TOKEN=123456:abcdefghijklmnopqrstuvwxyz\n"
        "ALLOWED_TELEGRAM_USER_ID=42\n",
        encoding="utf-8",
    )
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    monkeypatch.delenv("ALLOWED_TELEGRAM_USER_ID", raising=False)

    settings = load_config(_config_path(), env_path)

    assert settings.llm.order == ["groq", "gemini", "openrouter", "nvidia"]
    assert settings.llm.providers["openrouter"].extra_body == {
        "reasoning": {"enabled": False}
    }
    assert settings.llm.providers["nvidia"].extra_body == {
        "chat_template_kwargs": {"enable_thinking": False}
    }
    assert settings.llm.providers["nvidia"].key_env == "NVIDIA_API_KEY"
    assert settings.pipeline.download_backend == "yt-dlp"
    assert settings.pipeline.instaloader_fallback is True
    assert settings.pipeline.gallerydl_sleep_request_s == "5.0-8.0"
    assert settings.pipeline.gallerydl_destination == "./data/downloads/instagram"
    assert settings.pipeline.gallerydl_archive_file == "./data/downloads/archive.txt"
    assert [category.key for category in settings.categories] == [
        "ai",
        "dsa",
        "productivity",
        "career",
        "health",
        "finance",
        "news",
        "other",
    ]
    assert settings.worker.heartbeat_interval_s == 60
    assert settings.worker.heartbeat_alert_after_s == 300
    assert settings.backup.media_keep == 7
    assert settings.lightrag.enabled is True
    assert settings.lightrag.auto_sync is True
    assert settings.lightrag.env_file == ".lightrag/.env"
    assert settings.lightrag.state_file == ".lightrag/sync_state.json"
    assert settings.lightrag.timeout_s == 300


def test_invalid_telegram_user_id_is_readable(tmp_path, monkeypatch) -> None:
    env_path = tmp_path / ".env"
    env_path.write_text(
        "TELEGRAM_BOT_TOKEN=token\nALLOWED_TELEGRAM_USER_ID=not-a-number\n",
        encoding="utf-8",
    )
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    monkeypatch.delenv("ALLOWED_TELEGRAM_USER_ID", raising=False)

    with pytest.raises(ConfigError, match="numeric Telegram user ID"):
        load_config(_config_path(), env_path)


def _settings_copy(tmp_path: Path, mutate) -> tuple[Path, Path]:
    import yaml

    raw = yaml.safe_load(_config_path().read_text(encoding="utf-8"))
    mutate(raw)
    config_path = tmp_path / "config.yaml"
    config_path.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")
    env_path = tmp_path / ".env"
    env_path.write_text(
        "TELEGRAM_BOT_TOKEN=123456:abcdefghijklmnopqrstuvwxyz\n"
        "ALLOWED_TELEGRAM_USER_ID=42\n",
        encoding="utf-8",
    )
    return config_path, env_path


def _clear_telegram_env(monkeypatch) -> None:
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    monkeypatch.delenv("ALLOWED_TELEGRAM_USER_ID", raising=False)


@pytest.mark.parametrize(
    ("key", "value", "match"),
    [
        ("download_backend", "curl", "download_backend"),
        ("gallerydl_sleep_request_s", "8-5", "sleep request range"),
        ("gallerydl_sleep_request_s", "0", "sleep request range"),
        ("gallerydl_sleep_request_s", "quick", "gallerydl_sleep_request_s"),
    ],
)
def test_invalid_download_settings_are_rejected(
    tmp_path: Path, monkeypatch, key: str, value, match: str
) -> None:
    config_path, env_path = _settings_copy(
        tmp_path, lambda raw: raw["pipeline"].__setitem__(key, value)
    )
    _clear_telegram_env(monkeypatch)

    with pytest.raises(ConfigError, match=match):
        load_config(config_path, env_path)
