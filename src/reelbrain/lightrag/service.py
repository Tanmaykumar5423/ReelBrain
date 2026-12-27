"""Reusable LightRAG sync configuration for runtime hooks and Telegram."""

from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

from reelbrain.lightrag.setup_env import (
    DEFAULT_HOST,
    DEFAULT_PORT,
    load_env_file,
)
from reelbrain.lightrag.sync import (
    DEFAULT_POLL_INTERVAL_S,
    DEFAULT_TIMEOUT_S,
    LightRAGClient,
    LightRAGSyncError,
    SyncResult,
    sync_documents,
)

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_ENV_FILE = ".lightrag/.env"
DEFAULT_STATE_FILE = ".lightrag/sync_state.json"


def resolve_api_key(env_file: Path | str, name: str = "LIGHTRAG_API_KEY") -> str:
    """Read the private API key from the env file or process environment."""
    path = Path(env_file)
    values = load_env_file(path) if path.exists() else {}
    return (values.get(name) or os.environ.get(name, "")).strip()


def resolve_base_url(env_file: Path | str, override: str | None = None) -> str:
    """Resolve the loopback LightRAG base URL without exposing secrets."""
    if override:
        return override.rstrip("/")
    env_url = os.environ.get("LIGHTRAG_BASE_URL", "").strip()
    if env_url:
        return env_url.rstrip("/")
    path = Path(env_file)
    values = load_env_file(path) if path.exists() else {}
    host = values.get("HOST", DEFAULT_HOST)
    port = values.get("PORT", str(DEFAULT_PORT))
    if host in ("0.0.0.0", "::"):
        host = "127.0.0.1"
    host_part = f"[{host}]" if ":" in host else host
    return f"http://{host_part}:{port}"


def build_client(
    env_file: Path | str,
    *,
    base_url: str | None = None,
    api_key_env: str = "LIGHTRAG_API_KEY",
    timeout_s: float = 60.0,
) -> LightRAGClient:
    """Create a LightRAG client or raise a readable configuration error."""
    api_key = resolve_api_key(env_file, api_key_env)
    if not api_key:
        raise LightRAGSyncError(
            f"LightRAG API key not found in {env_file} ({api_key_env}). "
            "Run: python scripts/lightrag_setup.py"
        )
    return LightRAGClient(
        resolve_base_url(env_file, base_url),
        api_key,
        timeout_s=timeout_s,
    )


def summarize_sync(results: list[SyncResult], *, dry_run: bool = False) -> str:
    """Return a short human summary of sync actions."""
    counts: dict[str, int] = {}
    for result in results:
        counts[result.action] = counts.get(result.action, 0) + 1
    parts = [f"{count}={counts[count]}" for count in sorted(counts)]
    prefix = "Dry run (server not contacted)" if dry_run else "Synced"
    detail = ", ".join(parts) if parts else "no indexable reels"
    return f"{prefix}: {len(results)} reels ({detail})"


def _resolve_path(root: Path, value: str | Path) -> Path:
    path = Path(value)
    return path if path.is_absolute() else root / path


class LightRAGSyncService:
    """Run incremental or full LightRAG syncs with configured paths."""

    def __init__(
        self,
        db_path: Path | str,
        *,
        env_file: Path | str,
        state_file: Path | str,
        base_url: str | None = None,
        timeout_s: float = DEFAULT_TIMEOUT_S,
        poll_interval_s: float = DEFAULT_POLL_INTERVAL_S,
        api_key_env: str = "LIGHTRAG_API_KEY",
        client_factory: Callable[..., Any] | None = None,
    ) -> None:
        self.db_path = Path(db_path)
        self.env_file = Path(env_file)
        self.state_file = Path(state_file)
        self.base_url = base_url
        self.timeout_s = timeout_s
        self.poll_interval_s = poll_interval_s
        self.api_key_env = api_key_env
        self._client_factory = client_factory

    def _client(self) -> Any:
        factory = self._client_factory or build_client
        if factory is build_client:
            return build_client(
                self.env_file,
                base_url=self.base_url,
                api_key_env=self.api_key_env,
                timeout_s=60.0,
            )
        return factory(
            self.env_file,
            base_url=self.base_url,
            api_key_env=self.api_key_env,
        )

    def run(
        self,
        *,
        full: bool = False,
        reel_ids: list[int] | None = None,
        limit: int | None = None,
        dry_run: bool = False,
        on_result: Callable[[SyncResult], None] | None = None,
    ) -> list[SyncResult]:
        client = None if dry_run else self._client()
        return sync_documents(
            self.db_path,
            self.state_file,
            client,
            reel_ids=reel_ids,
            limit=limit,
            full=full,
            timeout_s=self.timeout_s,
            poll_interval_s=self.poll_interval_s,
            on_result=on_result,
        )


def service_from_settings(
    settings: Any,
    *,
    root: Path | str | None = None,
    client_factory: Callable[..., Any] | None = None,
) -> LightRAGSyncService | None:
    """Build a sync service from app settings, or None when LightRAG is absent."""
    config = getattr(settings, "lightrag", None)
    if config is None:
        return None
    base = Path(root) if root is not None else REPO_ROOT
    data_dir = Path(settings.app.data_dir)
    env_file = _resolve_path(
        base, getattr(config, "env_file", DEFAULT_ENV_FILE) or DEFAULT_ENV_FILE
    )
    state_file = _resolve_path(
        base, getattr(config, "state_file", DEFAULT_STATE_FILE) or DEFAULT_STATE_FILE
    )
    return LightRAGSyncService(
        data_dir / "reelbrain.db",
        env_file=env_file,
        state_file=state_file,
        base_url=getattr(config, "base_url", None),
        timeout_s=float(getattr(config, "timeout_s", DEFAULT_TIMEOUT_S)),
        poll_interval_s=float(
            getattr(config, "poll_interval_s", DEFAULT_POLL_INTERVAL_S)
        ),
        client_factory=client_factory,
    )
