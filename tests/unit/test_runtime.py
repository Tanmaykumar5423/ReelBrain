from __future__ import annotations

import sqlite3
import types
from pathlib import Path

import pytest

from reelbrain import runtime


class _StopWorker(Exception):
    pass


def test_run_worker_wires_keyword_only_embedder(monkeypatch, tmp_path: Path) -> None:
    """Regression: run_worker passed model positionally and crashed at startup."""
    connection = sqlite3.connect(":memory:")
    settings = types.SimpleNamespace(
        app=types.SimpleNamespace(
            log_level="INFO", data_dir=tmp_path, timezone="Asia/Kolkata"
        ),
        telegram_bot_token="123:test",
        allowed_telegram_user_id=1,
        llm=types.SimpleNamespace(
            order=[],
            providers={},
            local_only=False,
            max_output_tokens=700,
            temperature=0.2,
        ),
        categories=[],
        embeddings=types.SimpleNamespace(model="BAAI/bge-small-en-v1.5"),
        transcribe=types.SimpleNamespace(
            provider="groq",
            model="base",
            device="cpu",
            compute_type="int8",
            groq_model="whisper-large-v3-turbo",
        ),
        worker=types.SimpleNamespace(
            poll_interval_s=3,
            max_attempts=6,
            backoff_base_s=120,
            backoff_max_s=21600,
            stale_running_after_s=900,
            import_priority=0,
            import_min_interval_s=20,
        ),
        backup=types.SimpleNamespace(enabled=False, hour_local=3, keep=7),
    )
    embedder_calls: list[str] = []
    quick_check: list[str] = []

    class KeywordOnlyEmbedder:
        def __init__(self, *, model_name: str = "BAAI/bge-small-en-v1.5") -> None:
            embedder_calls.append(model_name)

    class FakeBot:
        def __init__(self, token: str) -> None:
            self.token = token

        async def initialize(self) -> None:
            return None

        async def shutdown(self) -> None:
            return None

    class StopWorker:
        def __init__(self, connection: sqlite3.Connection, **kwargs) -> None:
            self.connection = connection
            self.kwargs = kwargs

        def run_forever(self) -> None:
            quick_check.append(
                self.connection.execute("PRAGMA quick_check").fetchone()[0]
            )
            raise _StopWorker

    monkeypatch.setattr(runtime, "_settings", lambda: settings)
    monkeypatch.setattr(runtime, "setup_logging", lambda *args, **kwargs: None)
    monkeypatch.setattr(runtime, "connect", lambda path: connection)
    monkeypatch.setattr(runtime, "clear_temp_root", lambda root: None)
    monkeypatch.setattr(runtime, "Bot", FakeBot)
    monkeypatch.setattr(
        runtime, "TelegramNotifier", lambda bot: types.SimpleNamespace()
    )
    monkeypatch.setattr(runtime, "LLMRouter", lambda *args, **kwargs: object())
    monkeypatch.setattr(
        runtime, "make_enrichment_step", lambda *args, **kwargs: (lambda row: {})
    )
    monkeypatch.setattr(runtime, "Embedder", KeywordOnlyEmbedder)
    monkeypatch.setattr(runtime, "create_backend", lambda conn: object())
    monkeypatch.setattr(
        runtime, "make_index_step", lambda *args, **kwargs: (lambda row: None)
    )
    monkeypatch.setattr(
        runtime, "make_media_step", lambda *args, **kwargs: (lambda row: None)
    )
    monkeypatch.setattr(
        runtime, "make_failure_notifier", lambda *args, **kwargs: (lambda *x: None)
    )
    monkeypatch.setattr(
        runtime,
        "BackgroundScheduler",
        lambda **kwargs: types.SimpleNamespace(
            running=False, shutdown=lambda **kw: None
        ),
    )
    monkeypatch.setattr(runtime, "Worker", StopWorker)

    with pytest.raises(_StopWorker):
        runtime.run_worker()

    assert embedder_calls == ["BAAI/bge-small-en-v1.5"]
    assert quick_check == ["ok"]


class _StopBot(Exception):
    pass


def test_run_bot_wires_hybrid_search_with_embeddings(
    monkeypatch, tmp_path: Path
) -> None:
    """Regression: the bot searched with keyword-only defaults."""
    settings = types.SimpleNamespace(
        app=types.SimpleNamespace(
            log_level="INFO", data_dir=tmp_path, timezone="Asia/Kolkata"
        ),
        telegram_bot_token="123:test",
        allowed_telegram_user_id=1,
        embeddings=types.SimpleNamespace(model="BAAI/bge-small-en-v1.5"),
    )
    captured: dict[str, object] = {}
    calls: dict[str, object] = {}
    backend = object()

    class FakeEmbedder:
        def __init__(self, *, model_name: str) -> None:
            calls["embedder_model"] = model_name

    class FakeApplication:
        def __init__(self) -> None:
            self.bot_data: dict[str, object] = {}

        def run_polling(self, **kwargs) -> None:
            calls["run_polling"] = kwargs
            search = self.bot_data["search"]
            captured["result"] = search("connection", "mind", limit=5)
            raise _StopBot

    application = FakeApplication()

    def fake_hybrid_search(connection, query, *, limit, embedder, vector_backend):
        calls["search"] = (connection, query, limit, embedder, vector_backend)
        return ["hit"]

    monkeypatch.setattr(runtime, "_settings", lambda: settings)
    monkeypatch.setattr(runtime, "setup_logging", lambda *args, **kwargs: None)
    monkeypatch.setattr(runtime, "connect", lambda path: sqlite3.connect(":memory:"))
    monkeypatch.setattr(
        runtime,
        "build_application",
        lambda settings, *, connection: application,
    )
    monkeypatch.setattr(runtime, "register_scheduled_jobs", lambda app, settings: None)
    monkeypatch.setattr(runtime, "Embedder", FakeEmbedder)
    monkeypatch.setattr(runtime, "create_backend", lambda connection: backend)
    monkeypatch.setattr(runtime, "hybrid_search", fake_hybrid_search)

    with pytest.raises(_StopBot):
        runtime.run_bot()

    assert captured["result"] == ["hit"]
    assert calls["embedder_model"] == "BAAI/bge-small-en-v1.5"
    connection, query, limit, embedder, vector_backend = calls["search"]
    assert (connection, query, limit, vector_backend) == (
        "connection",
        "mind",
        5,
        backend,
    )
    assert isinstance(embedder, FakeEmbedder)
