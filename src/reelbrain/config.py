"""Validated application configuration."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Literal

import yaml
from dotenv import load_dotenv
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

ROOT = Path(__file__).resolve().parents[2]


class ConfigError(RuntimeError):
    """Raised when application configuration cannot be loaded or validated."""


class AppConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    timezone: str
    data_dir: Path
    log_level: str


class CategoryConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key: str
    label: str
    description: str


class PipelineConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    max_duration_s: int = Field(gt=0)
    ytdlp_timeout_s: int = Field(gt=0)
    cookies_from_browser: str | None = None
    cookies_file: str | None = None
    download_backend: Literal["yt-dlp", "gallery-dl"] = "yt-dlp"
    instaloader_fallback: bool = True
    gallerydl_sleep_request_s: str = "5.0-8.0"
    gallerydl_destination: str = "./data/downloads/instagram"
    gallerydl_archive_file: str = "./data/downloads/archive.txt"
    keyframe_interval_s: float = Field(gt=0)
    max_frames_for_ocr: int = Field(ge=0)
    ocr_enabled: bool
    ocr_confidence_threshold: float = Field(ge=0, le=1)

    @field_validator("gallerydl_sleep_request_s")
    @classmethod
    def sleep_request_is_valid(cls, value: str) -> str:
        from reelbrain.worker.downloaders import validate_sleep_request

        return validate_sleep_request(value)


class TranscribeConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: Literal["local", "groq"]
    model: str
    device: str
    compute_type: str
    groq_model: str


class ProviderConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    base_url: str
    model: str
    key_env: str | None
    json_mode: Literal["json_object", "json_schema", "none"]
    limits: dict[str, int]
    fallback_models: list[str] = []
    extra_body: dict[str, Any] = Field(default_factory=dict)


class LLMConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    order: list[str] = Field(min_length=1)
    local_only: bool
    max_output_tokens: int = Field(gt=0)
    temperature: float = Field(ge=0, le=2)
    input_limits_chars: dict[str, int]
    providers: dict[str, ProviderConfig]

    @field_validator("order")
    @classmethod
    def providers_are_configured(cls, value: list[str]) -> list[str]:
        if len(set(value)) != len(value):
            raise ValueError("llm.order must not contain duplicates")
        return value


class EmbeddingsConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    model: str
    dim: int = Field(gt=0)


class SearchConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    fts_k: int = Field(gt=0)
    vec_k: int = Field(gt=0)
    rrf_k: int = Field(gt=0)
    page_size: int = Field(gt=0)
    session_ttl_min: int = Field(gt=0)


class RemindersConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    offsets_days: list[int]
    hour_local: int = Field(ge=0, le=23)
    late_grace_minutes: int = Field(ge=0)
    poll_interval_s: int = Field(gt=0)


class DigestConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    weekday: str
    hour_local: int = Field(ge=0, le=23)
    unseen_after_days: int = Field(ge=0)


class BackupConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool
    hour_local: int = Field(ge=0, le=23)
    keep: int = Field(gt=0)
    media_keep: int = Field(default=7, gt=0)


class WorkerConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    poll_interval_s: int = Field(gt=0)
    max_attempts: int = Field(gt=0)
    backoff_base_s: int = Field(gt=0)
    backoff_max_s: int = Field(gt=0)
    stale_running_after_s: int = Field(gt=0)
    import_priority: int
    live_priority: int
    import_min_interval_s: int = Field(ge=0)
    heartbeat_interval_s: int = Field(default=60, gt=0)
    heartbeat_alert_after_s: int = Field(default=300, gt=0)


class LightRAGConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool = True
    auto_sync: bool = True
    env_file: str = ".lightrag/.env"
    state_file: str = ".lightrag/sync_state.json"
    base_url: str | None = None
    timeout_s: float = Field(default=300, gt=0)
    poll_interval_s: float = Field(default=2, gt=0)


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    app: AppConfig
    categories: list[CategoryConfig] = Field(min_length=1)
    pipeline: PipelineConfig
    transcribe: TranscribeConfig
    llm: LLMConfig
    embeddings: EmbeddingsConfig
    search: SearchConfig
    reminders: RemindersConfig
    digest: DigestConfig
    backup: BackupConfig
    worker: WorkerConfig
    lightrag: LightRAGConfig = Field(default_factory=LightRAGConfig)
    telegram_bot_token: str
    allowed_telegram_user_id: int

    @field_validator("telegram_bot_token")
    @classmethod
    def token_is_present(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("TELEGRAM_BOT_TOKEN must not be empty")
        return value


def _read_yaml(path: Path) -> dict:
    try:
        with path.open(encoding="utf-8") as file:
            value = yaml.safe_load(file)
    except (OSError, yaml.YAMLError) as error:
        raise ConfigError(f"Unable to read config file {path}: {error}") from error
    if not isinstance(value, dict):
        raise ConfigError(f"Config file {path} must contain a YAML mapping")
    return value


def load_config(
    config_path: Path | str = ROOT / "config.yaml",
    env_path: Path | str = ROOT / ".env",
) -> Settings:
    """Load and validate YAML settings together with local environment secrets."""
    load_dotenv(env_path, override=False)
    raw = _read_yaml(Path(config_path))
    raw["telegram_bot_token"] = os.getenv("TELEGRAM_BOT_TOKEN", "")
    try:
        raw["allowed_telegram_user_id"] = int(os.getenv("ALLOWED_TELEGRAM_USER_ID", ""))
    except ValueError as error:
        raise ConfigError(
            "ALLOWED_TELEGRAM_USER_ID must be a numeric Telegram user ID"
        ) from error
    try:
        return Settings.model_validate(raw)
    except ValidationError as error:
        raise ConfigError(f"Invalid ReelBrain configuration: {error}") from error
