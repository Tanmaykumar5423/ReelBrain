from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from reelbrain.db.connection import connect
from reelbrain.lightrag.service import (
    LightRAGSyncService,
    build_client,
    resolve_api_key,
    resolve_base_url,
    service_from_settings,
    summarize_sync,
)
from reelbrain.lightrag.sync import LightRAGSyncError, SyncResult


def test_lightrag_service_env_resolution_and_missing_key(tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text(
        "HOST='0.0.0.0'\nPORT='9000'\nLIGHTRAG_API_KEY='secret-key'\n",
        encoding="utf-8",
    )
    assert resolve_api_key(env_file) == "secret-key"
    assert resolve_base_url(env_file) == "http://127.0.0.1:9000"
    assert resolve_base_url(env_file, "http://localhost:1/") == "http://localhost:1"
    client = build_client(env_file)
    assert client.base_url == "http://127.0.0.1:9000"
    # The secret must not appear in the client's error/string representation.
    assert "secret-key" not in repr(client)

    missing = tmp_path / "missing.env"
    with pytest.raises(LightRAGSyncError, match="API key not found"):
        build_client(missing)


def test_summarize_sync_renders_actions() -> None:
    results = [
        SyncResult(1, "reelbrain-reel-1.md", "inserted", "doc-1"),
        SyncResult(2, "reelbrain-reel-2.md", "skipped"),
    ]
    assert summarize_sync(results) == "Synced: 2 reels (inserted=1, skipped=1)"
    assert summarize_sync(results, dry_run=True).startswith("Dry run")
    assert summarize_sync([]) == "Synced: 0 reels (no indexable reels)"


def _seed_db(path: Path) -> None:
    connection = connect(path, load_vector_extension=False)
    connection.execute(
        "INSERT INTO reels(shortcode, url, title, summary, category, processing_state) "
        "VALUES ('ABC', 'https://instagram.test/ABC', 'Study', 'Summary text', "
        "'productivity', 'complete')"
    )
    connection.commit()
    connection.close()


def test_sync_service_runs_dry_run_and_real_sync_with_injected_client(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "reelbrain.db"
    _seed_db(db_path)
    state_file = tmp_path / "state.json"
    service = LightRAGSyncService(
        db_path,
        env_file=tmp_path / "missing.env",
        state_file=state_file,
        client_factory=lambda *a, **k: None,
    )
    results = service.run(dry_run=True)
    assert [result.action for result in results] == ["would_insert"]
    assert not state_file.exists()

    class FakeClient:
        def __init__(self) -> None:
            self.inserted = []

        def list_documents(self):
            return []

        def insert_and_wait(self, markdown, file_source, **_kwargs):
            self.inserted.append((markdown, file_source))
            return [{"id": "doc-1", "file_path": file_source}]

    client = FakeClient()
    service = LightRAGSyncService(
        db_path,
        env_file=tmp_path / "missing.env",
        state_file=state_file,
        client_factory=lambda *args, **kwargs: client,
    )
    results = service.run(full=True)
    assert [result.action for result in results] == ["inserted"]
    assert results[0].doc_id == "doc-1"
    assert client.inserted
    assert state_file.exists()


def test_service_from_settings_resolves_relative_paths(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    (data_dir).mkdir()
    settings = SimpleNamespace(
        app=SimpleNamespace(data_dir=data_dir),
        lightrag=SimpleNamespace(
            enabled=True,
            auto_sync=True,
            env_file=".lightrag/.env",
            state_file=".lightrag/sync_state.json",
            base_url=None,
            timeout_s=12,
            poll_interval_s=1,
        ),
    )
    service = service_from_settings(settings, root=tmp_path)
    assert service is not None
    assert service.db_path == data_dir / "reelbrain.db"
    assert service.env_file == tmp_path / ".lightrag" / ".env"
    assert service.state_file == tmp_path / ".lightrag" / "sync_state.json"
    assert service.timeout_s == 12
    assert (
        service_from_settings(SimpleNamespace(app=settings.app), root=tmp_path) is None
    )
