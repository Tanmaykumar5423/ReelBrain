from __future__ import annotations

import importlib.util
import io
import json
import sqlite3
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

import pytest
import yaml

from reelbrain.db.migrate import migrate
from reelbrain.lightrag.setup_env import (
    LightRAGSetupError,
    LoginSecrets,
    build_lightrag_env,
    build_server_launch,
    create_lightrag_environment,
    install_commands,
    load_env_file,
    server_executable,
    write_env_file,
)
from reelbrain.lightrag.sync import (
    LightRAGClient,
    LightRAGClientError,
    LightRAGSyncError,
    LightRAGTimeoutError,
    StateError,
    TransportResponse,
    content_hash,
    format_reel_markdown,
    load_reel_documents,
    load_state,
    reel_file_source,
    save_state,
    sync_documents,
    urllib_transport,
)

ROOT = Path(__file__).resolve().parents[2]


def _load_script(name: str):
    path = ROOT / "scripts" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"script_{name}", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _config() -> dict[str, Any]:
    return {
        "llm": {
            "order": ["groq", "gemini", "openrouter", "nvidia", "ollama"],
            "providers": {
                "groq": {
                    "base_url": "https://api.groq.test/openai/v1",
                    "model": "groq-model",
                    "key_env": "GROQ_API_KEY",
                },
                "gemini": {
                    "base_url": "https://gemini.test/v1beta/openai/",
                    "model": "gemini-2.5-flash",
                    "key_env": "GEMINI_API_KEY",
                },
                "openrouter": {
                    "base_url": "https://openrouter.test/api/v1",
                    "model": "nvidia/nemotron-3.5-lightning:free",
                    "fallback_models": ["nvidia/nemotron-3.5-super-vl:free"],
                    "extra_body": {"reasoning": {"enabled": False}},
                    "key_env": "OPENROUTER_API_KEY",
                },
                "nvidia": {
                    "base_url": "https://nvidia.test/v1",
                    "model": "nvidia/nemotron-3.5-super-vl-120b-a12b",
                    "extra_body": {"chat_template_kwargs": {"enable_thinking": False}},
                    "key_env": "NVIDIA_API_KEY",
                },
                "ollama": {
                    "base_url": "${OLLAMA_BASE_URL}",
                    "model": "<optional local model tag>",
                    "key_env": None,
                },
            },
        }
    }


def _base_env() -> dict[str, str]:
    return {
        "GROQ_API_KEY": "groq-test-key",
        "GEMINI_API_KEY": "gemini-test-key",
        "OPENROUTER_API_KEY": "openrouter-test-key",
        "NVIDIA_API_KEY": "nvidia-test-key",
    }


def _write_repo(root: Path, env: dict[str, str] | None = None) -> None:
    root.mkdir(parents=True, exist_ok=True)
    (root / "config.yaml").write_text(
        yaml.safe_dump(_config(), sort_keys=False), encoding="utf-8"
    )
    if env is not None:
        lines = [f"{key}={value}" for key, value in env.items()]
        (root / ".env").write_text("\n".join(lines) + "\n", encoding="utf-8")


def _fake_server_executable(root: Path) -> Path:
    relative = (
        Path(".lightrag-venv/Scripts/lightrag-server.exe")
        if sys.platform == "win32"
        else Path(".lightrag-venv/bin/lightrag-server")
    )
    executable = root.resolve() / relative
    executable.parent.mkdir(parents=True, exist_ok=True)
    executable.write_text("fake server placeholder", encoding="utf-8")
    return executable


# --- setup_env.py ---------------------------------------------------------


def test_build_env_defaults_to_gemini_and_generates_private_secrets(
    tmp_path: Path,
) -> None:
    root = tmp_path / "repo"
    _write_repo(root)
    values, provider, model = build_lightrag_env(root, repo_env=_base_env())

    assert (provider, model) == ("gemini", "gemini-2.5-flash")
    assert values["LLM_BINDING"] == "gemini"
    assert values["LLM_MODEL"] == "gemini-2.5-flash"
    assert values["LLM_BINDING_API_KEY"] == "gemini-test-key"
    assert "LLM_BINDING_HOST" not in values
    assert "OPENAI_LLM_EXTRA_BODY" not in values
    assert values["EMBEDDING_BINDING"] == "gemini"
    assert values["EMBEDDING_MODEL"] == "gemini-embedding-001"
    assert values["EMBEDDING_DIM"] == "1536"
    assert values["EMBEDDING_BINDING_API_KEY"] == "gemini-test-key"
    assert values["HOST"] == "127.0.0.1"
    assert values["PORT"] == "9621"
    assert values["WORKING_DIR"] == str(root.resolve() / ".lightrag" / "data")
    assert values["INPUT_DIR"] == str(root.resolve() / ".lightrag" / "inputs")
    assert values["LOG_DIR"] == str(root.resolve() / ".lightrag" / "logs")
    assert values["LIGHTRAG_DEFAULT_UI"] == "webui"
    assert values["WEBUI_TITLE"] == "ReelBrain Graph"
    assert values["LIGHTRAG_KV_STORAGE"] == "JsonKVStorage"
    assert values["LIGHTRAG_DOC_STATUS_STORAGE"] == "JsonDocStatusStorage"
    assert values["LIGHTRAG_GRAPH_STORAGE"] == "NetworkXStorage"
    assert values["LIGHTRAG_VECTOR_STORAGE"] == "NanoVectorDBStorage"
    assert values["MAX_PARALLEL_INSERT"] == "1"
    assert values["MAX_ASYNC_LLM"] == "2"
    assert values["ENTITY_EXTRACTION_USE_JSON"] == "true"

    assert values["AUTH_ACCOUNTS"].startswith("admin:")
    password = values["AUTH_ACCOUNTS"].removeprefix("admin:")
    assert len(values["LIGHTRAG_API_KEY"]) >= 32
    assert len(values["TOKEN_SECRET"]) >= 32
    assert len(password) >= 24

    second, _, _ = build_lightrag_env(root, repo_env=_base_env())
    for key in ("LIGHTRAG_API_KEY", "TOKEN_SECRET", "AUTH_ACCOUNTS"):
        assert second[key] != values[key]


def test_build_env_maps_openrouter_and_nvidia_overrides(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    _write_repo(root)
    secrets = LoginSecrets("api", "token", "password")

    values, provider, model = build_lightrag_env(
        root,
        llm_provider="openrouter",
        repo_env=_base_env(),
        login_secrets=secrets,
    )
    assert provider == "openrouter"
    assert model == "nvidia/nemotron-3.5-lightning:free"
    assert values["LLM_BINDING"] == "openai"
    assert values["LLM_BINDING_HOST"] == "https://openrouter.test/api/v1"
    assert values["LLM_BINDING_API_KEY"] == "openrouter-test-key"
    assert json.loads(values["OPENAI_LLM_EXTRA_BODY"]) == {
        "reasoning": {"enabled": False},
        "models": ["nvidia/nemotron-3.5-super-vl:free"],
    }
    assert values["AUTH_ACCOUNTS"] == "admin:password"

    nvidia, provider, model = build_lightrag_env(
        root,
        llm_provider="nvidia",
        llm_model="custom/nvidia-model",
        repo_env=_base_env(),
        login_secrets=secrets,
    )
    assert provider == "nvidia"
    assert model == "custom/nvidia-model"
    assert nvidia["LLM_BINDING"] == "openai"
    assert nvidia["LLM_BINDING_HOST"] == "https://nvidia.test/v1"
    assert nvidia["LLM_MODEL"] == "custom/nvidia-model"
    assert json.loads(nvidia["OPENAI_LLM_EXTRA_BODY"]) == {
        "chat_template_kwargs": {"enable_thinking": False}
    }


def test_build_env_errors_are_explicit(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    _write_repo(root)

    env = _base_env()
    env.pop("GEMINI_API_KEY")
    with pytest.raises(LightRAGSetupError, match="GEMINI_API_KEY"):
        build_lightrag_env(root, repo_env=env)

    with pytest.raises(LightRAGSetupError, match="Unknown LLM provider 'nope'"):
        build_lightrag_env(root, llm_provider="nope", repo_env=_base_env())

    no_openrouter = _base_env()
    no_openrouter.pop("OPENROUTER_API_KEY")
    with pytest.raises(LightRAGSetupError, match="has no usable key/model"):
        build_lightrag_env(root, llm_provider="openrouter", repo_env=no_openrouter)

    with pytest.raises(LightRAGSetupError, match="No configured cloud LLM"):
        build_lightrag_env(root, repo_env={})

    with pytest.raises(LightRAGSetupError, match="no usable model"):
        build_lightrag_env(
            root, llm_provider="gemini", llm_model="<placeholder>", repo_env=_base_env()
        )

    (root / "config.yaml").write_text("{}", encoding="utf-8")
    with pytest.raises(LightRAGSetupError, match="missing llm"):
        build_lightrag_env(root, repo_env=_base_env())


def test_create_environment_preserves_secrets_unless_forced(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    _write_repo(root, _base_env())

    first = create_lightrag_environment(
        root, login_secrets=LoginSecrets("api-1", "token-1", "pw-1")
    )
    assert first.created is True
    assert first.provider == "gemini"
    assert first.model == "gemini-2.5-flash"
    assert first.env_path == root.resolve() / ".lightrag" / ".env"
    assert first.server_installed is False
    for directory in ("data", "inputs", "logs"):
        assert (first.env_path.parent / directory).is_dir()
    values = load_env_file(first.env_path)
    assert values["LIGHTRAG_API_KEY"] == "api-1"
    assert values["TOKEN_SECRET"] == "token-1"
    assert values["AUTH_ACCOUNTS"] == "admin:pw-1"

    second = create_lightrag_environment(root)
    assert second.created is False
    assert second.provider == "gemini"
    assert second.model == "gemini-2.5-flash"
    assert load_env_file(first.env_path)["LIGHTRAG_API_KEY"] == "api-1"

    forced = create_lightrag_environment(
        root, force=True, login_secrets=LoginSecrets("api-2", "token-2", "pw-2")
    )
    assert forced.created is True
    assert load_env_file(first.env_path)["LIGHTRAG_API_KEY"] == "api-2"

    other = tmp_path / "other"
    _write_repo(other, _base_env())
    created = create_lightrag_environment(
        other, llm_provider="openrouter", repo_env=_base_env()
    )
    assert created.provider == "openrouter"
    again = create_lightrag_environment(other, repo_env=_base_env())
    assert again.created is False
    assert again.provider == "openrouter"
    assert again.model == "nvidia/nemotron-3.5-lightning:free"


def test_env_file_round_trip_quotes_special_values(tmp_path: Path) -> None:
    path = tmp_path / "env" / "test.env"
    values = {
        "PLAIN": "abc-123_./",
        "WITH_SPACE": "hello world",
        "QUOTE": 'it\'s "quoted"\nmultiline\\',
        "EMPTY": "",
    }
    write_env_file(path, values)
    assert load_env_file(path) == values

    with_special = tmp_path / "special.env"
    with_special.write_text("A=plain\nB='quoted value'\n", encoding="utf-8")
    assert load_env_file(with_special) == {"A": "plain", "B": "quoted value"}
    assert load_env_file(tmp_path / "missing.env") == {}


def test_install_commands_and_server_launch(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    _write_repo(root, _base_env())

    commands = install_commands(root, python_executable="python-test")
    venv_python = (
        root.resolve() / ".lightrag-venv" / "Scripts" / "python.exe"
        if sys.platform == "win32"
        else root.resolve() / ".lightrag-venv" / "bin" / "python"
    )
    assert commands == [
        ["python-test", "-m", "venv", str(root.resolve() / ".lightrag-venv")],
        [
            str(venv_python),
            "-m",
            "pip",
            "install",
            "--disable-pip-version-check",
            "lightrag-hku[api]==1.5.8",
        ],
    ]
    venv_python.parent.mkdir(parents=True)
    venv_python.write_text("", encoding="utf-8")
    assert install_commands(root, python_executable="python-test") == [commands[1]]
    assert server_executable(root) is None

    created = create_lightrag_environment(
        root, login_secrets=LoginSecrets("api-key", "token", "pw")
    )
    with pytest.raises(LightRAGSetupError, match="not installed"):
        build_server_launch(root)

    executable = _fake_server_executable(root)
    assert server_executable(root) == executable
    assert create_lightrag_environment(root).server_installed is True

    launch = build_server_launch(root, base_env={"PATH": "C:/fake"})
    expected_root = root.resolve() / ".lightrag"
    assert launch.command == [
        str(executable),
        "--host",
        "127.0.0.1",
        "--port",
        "9621",
        "--working-dir",
        str(expected_root / "data"),
        "--input-dir",
        str(expected_root / "inputs"),
    ]
    assert launch.cwd == expected_root
    assert launch.url == "http://127.0.0.1:9621"
    assert launch.username == "admin"
    assert launch.env["LIGHTRAG_API_KEY"] == "api-key"
    assert launch.env["PATH"] == "C:/fake"
    assert launch.env["PYTHONIOENCODING"] == "utf-8"
    assert launch.env["PYTHONUTF8"] == "1"

    text = created.env_path.read_text(encoding="utf-8")
    created.env_path.write_text(
        text.replace("HOST='127.0.0.1'", "HOST='0.0.0.0'"), encoding="utf-8"
    )
    with pytest.raises(LightRAGSetupError, match="non-loopback HOST"):
        build_server_launch(root)

    created.env_path.unlink()
    with pytest.raises(LightRAGSetupError, match="not configured yet"):
        build_server_launch(root)


def test_setup_cli_reports_without_leaking_secrets(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = tmp_path / "repo"
    _write_repo(root, _base_env())
    module = _load_script("lightrag_setup")

    code = module.main(
        [
            "--root",
            str(root),
            "--provider",
            "openrouter",
            "--model",
            "custom/model",
        ]
    )
    assert code == 0
    captured = capsys.readouterr()
    output = captured.out + captured.err
    assert "Provider: openrouter" in output
    assert "Model: custom/model" in output
    assert "http://127.0.0.1:9621" in output
    assert "[created]" in output
    assert "Server installed: no" in output
    assert "python scripts/lightrag_setup.py --install" in output

    values = load_env_file(root.resolve() / ".lightrag" / ".env")
    secrets_to_hide = [
        values["LIGHTRAG_API_KEY"],
        values["TOKEN_SECRET"],
        values["AUTH_ACCOUNTS"].split(":", 1)[1],
        values["LLM_BINDING_API_KEY"],
        values["EMBEDDING_BINDING_API_KEY"],
        *_base_env().values(),
    ]
    for secret in secrets_to_hide:
        assert secret
        assert secret not in output

    code = module.main(["--root", str(root)])
    assert code == 0
    rerun_output = capsys.readouterr().out
    assert "existing" in rerun_output
    assert "Provider: openrouter" in rerun_output
    assert (
        load_env_file(root.resolve() / ".lightrag" / ".env")["LIGHTRAG_API_KEY"]
        == values["LIGHTRAG_API_KEY"]
    )
    for secret in secrets_to_hide:
        assert secret not in rerun_output

    bad_root = tmp_path / "bad"
    env = _base_env()
    env.pop("GEMINI_API_KEY")
    _write_repo(bad_root, env)
    code = module.main(["--root", str(bad_root)])
    assert code == 1
    assert "GEMINI_API_KEY" in capsys.readouterr().err


def test_server_cli_check_and_launch_without_leaking_secrets(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = tmp_path / "repo"
    _write_repo(root, _base_env())
    created = create_lightrag_environment(
        root, login_secrets=LoginSecrets("api-key", "token", "pw")
    )
    executable = _fake_server_executable(root)
    module = _load_script("lightrag_server")

    assert module.main(["--root", str(root), "--check"]) == 0
    output = capsys.readouterr().out
    assert "http://127.0.0.1:9621" in output
    assert "http://127.0.0.1:9621/webui (username: admin)" in output
    assert "Launch check passed (server not started)." in output
    for secret in ("api-key", "token", "pw", "gemini-test-key"):
        assert secret not in output

    captured: dict[str, Any] = {}

    class FakeProcess:
        def __init__(self, command, cwd=None, env=None) -> None:
            captured.update(command=command, cwd=cwd, env=env)

        def wait(self) -> int:
            return 0

    monkeypatch.setattr(module.subprocess, "Popen", FakeProcess)
    assert module.main(["--root", str(root)]) == 0
    launch_output = capsys.readouterr().out
    assert "Press Ctrl+C to stop." in launch_output
    assert captured["command"][0] == str(executable)
    assert captured["cwd"] == root.resolve() / ".lightrag"
    assert captured["env"]["LIGHTRAG_API_KEY"] == "api-key"
    assert captured["env"]["LLM_MODEL"] == "gemini-2.5-flash"
    assert created.env_path.exists()


# --- sync.py: documents and state ---------------------------------------


def _sample_row(**overrides: Any) -> dict[str, Any]:
    row: dict[str, Any] = {
        "id": 7,
        "shortcode": "ABC123",
        "url": "https://www.instagram.com/reel/ABC123/",
        "source": "telegram",
        "author": "creator",
        "caption": "Caption text",
        "upload_date": "2026-12-01",
        "duration_s": 42,
        "transcript": "spoken words",
        "frame_text": "ON SCREEN",
        "source_language": "en",
        "title": "TCS NQT 2026",
        "summary": "Registration closes soon.",
        "category": "career",
        "tags": '["placement", "tcs"]',
        "key_points": '["Point one", "Point two"]',
        "action_items": '["Register before Dec 27"]',
        "deadline": "2026-12-27",
        "deadline_confidence": "high",
        "deadline_reason": "caption says closes Dec 27",
    }
    row.update(overrides)
    return row


def test_format_reel_markdown_is_deterministic_and_structured() -> None:
    row = _sample_row()
    markdown = format_reel_markdown(row)
    assert markdown == format_reel_markdown(row)
    assert markdown.endswith("\n")
    assert markdown.startswith("# TCS NQT 2026\n")

    sections = [
        "## Metadata",
        "## Summary",
        "## Key points",
        "## Action items",
        "## Caption",
        "## Transcript",
        "## On-screen text",
    ]
    positions = [markdown.index(section) for section in sections]
    assert positions == sorted(positions)
    assert "- URL: https://www.instagram.com/reel/ABC123/" in markdown
    assert "- Shortcode: ABC123" in markdown
    assert "- Creator: creator" in markdown
    assert "- Category: career" in markdown
    assert "- Deadline: 2026-12-27 (confidence: high)" in markdown
    assert "- Deadline note: caption says closes Dec 27" in markdown
    assert "- Upload date: 2026-12-01" in markdown
    assert "- Duration: 42 seconds" in markdown
    assert "- Tags: placement, tcs" in markdown
    assert "- Point one\n- Point two" in markdown
    assert "- Register before Dec 27" in markdown

    minimal = format_reel_markdown(
        {"id": 9, "summary": "Only summary here.", "tags": ["a", "b"]}
    )
    assert minimal.startswith("# Only summary here\n")
    assert "## Summary\n\nOnly summary here." in minimal
    assert "- Tags: a, b" in minimal
    for absent in ("Caption", "Transcript", "On-screen text", "Key points"):
        assert f"## {absent}" not in minimal

    long_summary = "x" * 100
    truncated = format_reel_markdown({"id": 10, "summary": long_summary})
    assert truncated.splitlines()[0] == "# " + "x" * 77 + "..."
    assert format_reel_markdown({"id": 11, "shortcode": "SC9"}).startswith(
        "# Reel SC9\n"
    )


def _create_db(path: Path, rows: list[dict[str, Any]]) -> Path:
    connection = sqlite3.connect(path)
    try:
        migrate(connection)
    finally:
        connection.close()
    for row in rows:
        _insert_reel(path, **row)
    return path


def _insert_reel(db: Path, **fields: Any) -> int:
    connection = sqlite3.connect(db)
    try:
        if "id" not in fields:
            fields["id"] = connection.execute(
                "SELECT COALESCE(MAX(id), 0) + 1 FROM reels"
            ).fetchone()[0]
        reel_id = int(fields["id"])
        values = {
            "shortcode": f"SC{reel_id:03d}",
            "url": f"https://www.instagram.com/reel/SC{reel_id:03d}/",
            **fields,
        }
        columns = list(values)
        connection.execute(
            f"INSERT INTO reels ({', '.join(columns)}) "
            f"VALUES ({', '.join('?' for _ in columns)})",
            [values[column] for column in columns],
        )
        connection.commit()
        return reel_id
    finally:
        connection.close()


def _update_reel(db: Path, reel_id: int, **fields: Any) -> None:
    connection = sqlite3.connect(db)
    try:
        assignments = ", ".join(f"{column} = ?" for column in fields)
        connection.execute(
            f"UPDATE reels SET {assignments} WHERE id = ?",
            [*fields.values(), reel_id],
        )
        connection.commit()
    finally:
        connection.close()


def test_load_reel_documents_reads_readonly_and_filters(tmp_path: Path) -> None:
    db = _create_db(
        tmp_path / "reels.db",
        [
            {"title": "Enriched", "summary": "Useful summary", "caption": "cap"},
            {"caption": "Only caption"},
            {"title": "Empty reel"},
            {"key_points": '["Only point"]'},
        ],
    )
    before = db.read_bytes()
    documents = load_reel_documents(db)
    assert [document.reel_id for document in documents] == [1, 2, 4]
    assert [document.file_source for document in documents] == [
        "reelbrain-reel-1.md",
        "reelbrain-reel-2.md",
        "reelbrain-reel-4.md",
    ]
    assert reel_file_source(1) == "reelbrain-reel-1.md"
    assert documents[0].title == "Enriched"
    assert documents[0].content_hash.startswith("sha256:")
    assert documents[0].content_hash == content_hash(documents[0].markdown)
    assert documents[1].title == "Reel SC002"
    assert "Only caption" in documents[1].markdown
    assert "- Only point" in documents[2].markdown
    assert "Empty reel" not in "".join(document.markdown for document in documents)
    assert db.read_bytes() == before

    assert [document.reel_id for document in load_reel_documents(db, limit=2)] == [
        1,
        2,
    ]
    assert [
        document.reel_id for document in load_reel_documents(db, reel_ids=[4, 2])
    ] == [2, 4]

    original_hash = documents[0].content_hash
    _update_reel(db, 1, summary="Changed summary")
    changed = load_reel_documents(db, reel_ids=[1])[0]
    assert changed.content_hash != original_hash

    with pytest.raises(LightRAGSyncError, match="Database not found"):
        load_reel_documents(tmp_path / "missing.db")
    with pytest.raises(LightRAGSyncError, match="positive integer"):
        load_reel_documents(db, limit=0)

    empty = tmp_path / "empty.db"
    sqlite3.connect(empty).close()
    with pytest.raises(LightRAGSyncError, match="Unable to read reels"):
        load_reel_documents(empty)


def test_state_round_trip_and_validation(tmp_path: Path) -> None:
    state_dir = tmp_path / "state"
    state_path = state_dir / "sync_state.json"
    assert load_state(state_path) == {}

    documents = {
        "reelbrain-reel-2.md": {
            "reel_id": 2,
            "content_hash": "sha256:x",
            "title": "Café ☕",
            "doc_id": "doc-2",
        },
        "reelbrain-reel-1.md": {
            "reel_id": 1,
            "content_hash": "sha256:y",
            "doc_id": "doc-1",
        },
    }
    save_state(state_path, documents)
    assert load_state(state_path) == documents
    raw = state_path.read_text(encoding="utf-8")
    assert raw.endswith("\n")
    assert "Café ☕" in raw
    payload = json.loads(raw)
    assert payload["version"] == 1
    assert list(payload["documents"]) == [
        "reelbrain-reel-1.md",
        "reelbrain-reel-2.md",
    ]
    assert list(state_dir.iterdir()) == [state_path]

    state_path.write_text("{not json", encoding="utf-8")
    with pytest.raises(StateError, match="Unable to read"):
        load_state(state_path)

    state_path.write_text("[]", encoding="utf-8")
    with pytest.raises(StateError, match="JSON object"):
        load_state(state_path)

    state_path.write_text(
        json.dumps({"version": 99, "documents": {}}), encoding="utf-8"
    )
    with pytest.raises(StateError, match="Unsupported"):
        load_state(state_path)

    state_path.write_text(json.dumps({"version": 1, "documents": []}), encoding="utf-8")
    with pytest.raises(StateError, match="invalid documents"):
        load_state(state_path)


# --- sync.py: HTTP client and incremental sync --------------------------


class FakeTime:
    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []

    def clock(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


class FakeLightRAG:
    """In-memory stand-in for LightRAG's document REST endpoints."""

    def __init__(
        self,
        *,
        expected_key: str = "test-key",
        fail_sources: set[str] | None = None,
        stuck_sources: set[str] | None = None,
        busy_deletes: int = 0,
        page_cap: int = 200,
        inject_conflict: set[str] | None = None,
    ) -> None:
        self.expected_key = expected_key
        self.fail_sources = set(fail_sources or ())
        self.stuck_sources = set(stuck_sources or ())
        self.busy_deletes = busy_deletes
        self.page_cap = page_cap
        self.inject_conflict = set(inject_conflict or ())
        self.calls: list[dict[str, Any]] = []
        self.documents: dict[str, dict[str, Any]] = {}
        self.texts: dict[str, str] = {}
        self.tracks: dict[str, dict[str, Any]] = {}
        self.inserts = 0
        self.deletes = 0
        self._next_number = 0

    def create_document(self, text: str, source: str) -> str:
        self._next_number += 1
        number = self._next_number
        doc_id = f"doc-{number}"
        track_id = f"track-{number}"
        states = ["pending", "processing", "processed"]
        if source in self.fail_sources:
            states = ["pending", "failed"]
        elif source in self.stuck_sources:
            states = ["pending"]
        self.inserts += 1
        self.documents[doc_id] = {
            "id": doc_id,
            "content_summary": text[:40],
            "content_length": len(text),
            "status": "pending",
            "created_at": "2026-12-25T00:00:00Z",
            "updated_at": "2026-12-25T00:00:00Z",
            "track_id": track_id,
            "chunks_count": 1,
            "error_msg": None,
            "metadata": {},
            "file_path": source,
        }
        self.texts[doc_id] = text
        self.tracks[track_id] = {
            "doc_id": doc_id,
            "states": states,
            "index": 0,
        }
        return track_id

    def _json(self, status: int, payload: Any) -> TransportResponse:
        return TransportResponse(
            status, json.dumps(payload, ensure_ascii=False).encode("utf-8")
        )

    def transport(
        self,
        method: str,
        url: str,
        headers: dict[str, str],
        body: bytes | None,
        timeout: float,
    ) -> TransportResponse:
        payload = json.loads(body.decode("utf-8")) if body else None
        self.calls.append(
            {
                "method": method,
                "url": url,
                "headers": dict(headers),
                "body": payload,
                "timeout": timeout,
            }
        )
        if headers.get("X-API-Key") != self.expected_key:
            return self._json(401, {"detail": "Invalid API key"})
        path = urllib.parse.urlsplit(url).path
        if method == "POST" and path == "/documents/text":
            source = payload["file_source"]
            if any(
                document["file_path"] == source for document in self.documents.values()
            ):
                return self._json(
                    409,
                    {
                        "detail": (
                            f"Document storage already contains '{source}' "
                            "(Status: processed). Delete the existing record "
                            "before re-inserting."
                        )
                    },
                )
            track_id = self.create_document(payload["text"], source)
            if source in self.inject_conflict:
                self.inject_conflict.discard(source)
                return self._json(
                    409,
                    {
                        "detail": (
                            f"Document storage already contains '{source}' "
                            "(Status: pending). Delete the existing record "
                            "before re-inserting."
                        )
                    },
                )
            return self._json(
                200,
                {"status": "success", "message": "received", "track_id": track_id},
            )
        if method == "GET" and path.startswith("/documents/track_status/"):
            track_id = urllib.parse.unquote(path.rsplit("/", 1)[-1])
            track = self.tracks.get(track_id)
            if track is None:
                return self._json(
                    200,
                    {
                        "track_id": track_id,
                        "documents": [],
                        "total_count": 0,
                        "status_summary": {},
                    },
                )
            document = self.documents[track["doc_id"]]
            index = track["index"]
            state = track["states"][min(index, len(track["states"]) - 1)]
            track["index"] = min(index + 1, len(track["states"]) - 1)
            document["status"] = state
            document["error_msg"] = "LLM quota exceeded" if state == "failed" else None
            return self._json(
                200,
                {
                    "track_id": track_id,
                    "documents": [dict(document)],
                    "total_count": 1,
                    "status_summary": {state: 1},
                },
            )
        if method == "POST" and path == "/documents/paginated":
            ordered = sorted(self.documents.values(), key=lambda doc: doc["id"])
            page = int(payload.get("page", 1))
            size = min(int(payload.get("page_size", 50)), self.page_cap)
            start = (page - 1) * size
            total = len(ordered)
            total_pages = max(1, (total + size - 1) // size)
            return self._json(
                200,
                {
                    "documents": ordered[start : start + size],
                    "pagination": {
                        "page": page,
                        "page_size": size,
                        "total_count": total,
                        "total_pages": total_pages,
                        "has_next": page < total_pages,
                        "has_prev": page > 1,
                    },
                    "status_counts": {},
                },
            )
        if method == "DELETE" and path == "/documents/delete_document":
            self.deletes += 1
            if self.busy_deletes > 0:
                self.busy_deletes -= 1
                return self._json(
                    200,
                    {"status": "busy", "message": "Pipeline is busy", "doc_id": None},
                )
            for doc_id in payload["doc_ids"]:
                self.documents.pop(doc_id, None)
            return self._json(
                200,
                {
                    "status": "deletion_started",
                    "message": "Deletion started",
                    "doc_id": payload["doc_ids"][0],
                },
            )
        return self._json(404, {"detail": f"Not found: {path}"})


def _client(fake: FakeLightRAG, clock: FakeTime) -> LightRAGClient:
    return LightRAGClient(
        "http://127.0.0.1:9621/",
        "test-key",
        transport=fake.transport,
        sleep=clock.sleep,
        clock=clock.clock,
    )


def test_sync_inserts_skips_unchanged_then_updates(tmp_path: Path) -> None:
    db = _create_db(
        tmp_path / "reels.db",
        [
            {
                "title": "Original title",
                "summary": "Original summary",
                "caption": "cap",
                "tags": '["ai", "study"]',
            }
        ],
    )
    state_path = tmp_path / "state" / "sync_state.json"
    fake = FakeLightRAG()
    clock = FakeTime()
    client = _client(fake, clock)

    first = sync_documents(db, state_path, client, now=lambda: "2026-12-25T00:00:00Z")
    assert [
        (result.reel_id, result.file_source, result.action, result.doc_id)
        for result in first
    ] == [(1, "reelbrain-reel-1.md", "inserted", "doc-1")]
    assert fake.inserts == 1
    assert fake.deletes == 0
    assert len(fake.documents) == 1
    assert {call["headers"]["X-API-Key"] for call in fake.calls} == {"test-key"}
    insert_call = [
        call for call in fake.calls if call["url"].endswith("/documents/text")
    ][0]
    assert insert_call["headers"]["Content-Type"] == ("application/json; charset=utf-8")
    assert insert_call["body"]["file_source"] == "reelbrain-reel-1.md"
    assert insert_call["body"]["text"] == fake.texts["doc-1"]
    assert insert_call["body"]["text"].startswith("# Original title\n")
    assert clock.sleeps == [2.0, 2.0]
    track_calls = [
        call for call in fake.calls if "/documents/track_status/" in call["url"]
    ]
    assert len(track_calls) == 3

    synced_at = "2026-12-25T00:00:00Z"
    state = load_state(state_path)
    assert state["reelbrain-reel-1.md"] == {
        "reel_id": 1,
        "content_hash": content_hash(fake.texts["doc-1"]),
        "doc_id": "doc-1",
        "status": "processed",
        "synced_at": synced_at,
    }

    calls_before = len(fake.calls)
    second = sync_documents(db, state_path, client, now=lambda: "2026-12-25T01:00:00Z")
    assert [(result.action, result.doc_id) for result in second] == [
        ("unchanged", "doc-1")
    ]
    assert len(fake.calls) == calls_before + 1
    assert fake.inserts == 1
    assert fake.deletes == 0
    assert load_state(state_path)["reelbrain-reel-1.md"]["synced_at"] == synced_at

    _update_reel(db, 1, summary="Updated summary text")
    third = sync_documents(db, state_path, client, now=lambda: "2026-12-25T02:00:00Z")
    assert [(result.action, result.doc_id) for result in third] == [
        ("updated", "doc-2")
    ]
    assert fake.inserts == 2
    assert fake.deletes == 1
    assert len(fake.documents) == 1
    assert fake.texts["doc-2"] == insert_call["body"]["text"].replace(
        "Original summary", "Updated summary text"
    )
    delete_call = [call for call in fake.calls if call["method"] == "DELETE"][-1]
    assert delete_call["body"] == {
        "doc_ids": ["doc-1"],
        "delete_file": False,
        "delete_llm_cache": False,
    }
    assert load_state(state_path)["reelbrain-reel-1.md"] == {
        "reel_id": 1,
        "content_hash": content_hash(fake.texts["doc-2"]),
        "doc_id": "doc-2",
        "status": "processed",
        "synced_at": "2026-12-25T02:00:00Z",
    }


def test_sync_full_mode_state_loss_and_conflict_recovery(tmp_path: Path) -> None:
    db = _create_db(tmp_path / "reels.db", [{"title": "One", "summary": "First"}])
    state_path = tmp_path / "sync_state.json"
    fake = FakeLightRAG()
    clock = FakeTime()
    client = _client(fake, clock)

    sync_documents(db, state_path, client)
    full = sync_documents(db, state_path, client, full=True)
    assert [(result.action, result.doc_id) for result in full] == [("updated", "doc-2")]
    assert (fake.inserts, fake.deletes, len(fake.documents)) == (2, 1, 1)

    state_path.unlink()
    lost = sync_documents(db, state_path, client)
    assert [(result.action, result.doc_id) for result in lost] == [("updated", "doc-3")]
    assert (fake.inserts, fake.deletes, len(fake.documents)) == (3, 2, 1)
    assert load_state(state_path)["reelbrain-reel-1.md"]["doc_id"] == "doc-3"

    conflict_fake = FakeLightRAG(inject_conflict={"reelbrain-reel-1.md"})
    conflict_clock = FakeTime()
    conflict_state = tmp_path / "conflict_state.json"
    recovered = sync_documents(
        db, conflict_state, _client(conflict_fake, conflict_clock)
    )
    assert [(result.action, result.doc_id) for result in recovered] == [
        ("inserted", "doc-2")
    ]
    assert (conflict_fake.inserts, conflict_fake.deletes) == (2, 1)
    assert list(conflict_fake.documents) == ["doc-2"]
    text_posts = [
        call
        for call in conflict_fake.calls
        if call["method"] == "POST" and call["url"].endswith("/documents/text")
    ]
    assert len(text_posts) == 2
    assert load_state(conflict_state)["reelbrain-reel-1.md"]["doc_id"] == "doc-2"


def test_sync_reports_failed_document_and_polling_timeout(tmp_path: Path) -> None:
    db = _create_db(tmp_path / "reels.db", [{"title": "One", "summary": "First"}])
    state_path = tmp_path / "sync_state.json"

    failing = FakeLightRAG(fail_sources={"reelbrain-reel-1.md"})
    failing_clock = FakeTime()
    with pytest.raises(LightRAGSyncError, match="LLM quota exceeded") as excinfo:
        sync_documents(
            db, state_path, _client(failing, failing_clock), poll_interval_s=1
        )
    assert "reelbrain-reel-1.md" in str(excinfo.value)
    assert failing_clock.sleeps == [1.0]
    assert failing.documents["doc-1"]["status"] == "failed"
    assert load_state(state_path) == {}

    stuck = FakeLightRAG(stuck_sources={"reelbrain-reel-1.md"})
    stuck_clock = FakeTime()
    with pytest.raises(LightRAGTimeoutError, match="Timed out after 5s") as timeout:
        sync_documents(
            db,
            state_path,
            _client(stuck, stuck_clock),
            timeout_s=5,
            poll_interval_s=2,
        )
    assert "pending" in str(timeout.value)
    assert stuck_clock.sleeps == [2.0, 2.0, 2.0]
    assert load_state(state_path) == {}


def test_dry_run_plans_without_network_or_state_writes(tmp_path: Path) -> None:
    db = _create_db(tmp_path / "reels.db", [{"title": "One", "summary": "First"}])
    state_path = tmp_path / "sync_state.json"

    plan = sync_documents(db, state_path, None)
    assert [(result.action, result.doc_id) for result in plan] == [
        ("would_insert", None)
    ]
    assert not state_path.exists()

    fake = FakeLightRAG()
    sync_documents(db, state_path, _client(fake, FakeTime()))
    calls_after_sync = len(fake.calls)

    assert [result.action for result in sync_documents(db, state_path, None)] == [
        "unchanged"
    ]
    _update_reel(db, 1, summary="Changed")
    assert [result.action for result in sync_documents(db, state_path, None)] == [
        "would_update"
    ]
    assert [
        result.action for result in sync_documents(db, state_path, None, full=True)
    ] == ["would_update"]
    assert len(fake.calls) == calls_after_sync

    _insert_reel(db, title="Two", summary="Second")
    assert [result.action for result in sync_documents(db, state_path, None)] == [
        "would_update",
        "would_insert",
    ]
    assert len(fake.calls) == calls_after_sync


def test_document_listing_paginates_and_delete_retries_busy() -> None:
    fake = FakeLightRAG(page_cap=1)
    fake.create_document("a", "reelbrain-reel-1.md")
    fake.create_document("b", "reelbrain-reel-2.md")
    fake.create_document("c", "reelbrain-reel-3.md")
    clock = FakeTime()
    client = _client(fake, clock)

    listed = client.list_documents()
    assert [doc["id"] for doc in listed] == ["doc-1", "doc-2", "doc-3"]
    pages = [
        call["body"]["page"]
        for call in fake.calls
        if call["url"].endswith("/documents/paginated")
    ]
    assert pages == [1, 2, 3]

    fake.calls.clear()
    fake.busy_deletes = 2
    client.delete_and_wait(
        ["doc-1"],
        file_source="reelbrain-reel-1.md",
        timeout_s=10,
        poll_interval_s=2,
    )
    assert list(fake.documents) == ["doc-2", "doc-3"]
    assert clock.sleeps == [2.0, 2.0]
    deletes = [call for call in fake.calls if call["method"] == "DELETE"]
    assert len(deletes) == 3

    stuck = FakeLightRAG(busy_deletes=99)
    stuck.create_document("a", "reelbrain-reel-1.md")
    stuck_clock = FakeTime()
    with pytest.raises(LightRAGTimeoutError, match="stayed busy"):
        _client(stuck, stuck_clock).delete_and_wait(
            ["doc-1"],
            file_source="reelbrain-reel-1.md",
            timeout_s=5,
            poll_interval_s=2,
        )
    assert stuck_clock.sleeps == [2.0, 2.0, 2.0]


def test_client_rejects_bad_key_and_http_errors() -> None:
    fake = FakeLightRAG(expected_key="right-key")
    wrong = LightRAGClient(
        "http://127.0.0.1:9621", "wrong-key", transport=fake.transport
    )
    with pytest.raises(LightRAGClientError, match="Check LIGHTRAG_API_KEY") as error:
        wrong.list_documents()
    assert error.value.status_code == 401

    with pytest.raises(ValueError, match="API key is required"):
        LightRAGClient("http://127.0.0.1:9621", "   ")

    def not_found(
        method: str,
        url: str,
        headers: dict[str, str],
        body: bytes | None,
        timeout: float,
    ) -> TransportResponse:
        return TransportResponse(404, b'{"detail":"missing"}')

    client = LightRAGClient("http://127.0.0.1:9621", "key", transport=not_found)
    with pytest.raises(LightRAGClientError, match="missing") as not_found_error:
        client.list_documents()
    assert not_found_error.value.status_code == 404


def test_urllib_transport_success_http_error_and_connection_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    url = "http://127.0.0.1:9621/documents/paginated"
    seen: dict[str, Any] = {}

    class FakeResponse:
        status = 200

        def __enter__(self) -> FakeResponse:
            return self

        def __exit__(self, *args: object) -> bool:
            return False

        def read(self) -> bytes:
            return b'{"ok":true}'

    def fake_urlopen(request: urllib.request.Request, timeout: float) -> Any:
        seen["request"] = request
        seen["timeout"] = timeout
        return FakeResponse()

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    response = urllib_transport(
        "POST",
        url,
        {"X-API-Key": "secret", "Content-Type": "application/json"},
        b"{}",
        12.0,
    )
    assert response == TransportResponse(200, b'{"ok":true}')
    assert seen["request"].get_method() == "POST"
    assert seen["request"].full_url == url
    assert seen["request"].data == b"{}"
    assert seen["request"].get_header("X-api-key") == "secret"
    assert seen["timeout"] == 12.0

    http_error = urllib.error.HTTPError(
        url, 409, "Conflict", {}, io.BytesIO(b'{"detail":"exists"}')
    )

    def raise_http_error(request: urllib.request.Request, timeout: float) -> Any:
        raise http_error

    monkeypatch.setattr(urllib.request, "urlopen", raise_http_error)
    conflict = urllib_transport("POST", url, {}, b"{}", 5.0)
    assert conflict == TransportResponse(409, b'{"detail":"exists"}')

    def raise_url_error(request: urllib.request.Request, timeout: float) -> Any:
        raise urllib.error.URLError("connection refused")

    monkeypatch.setattr(urllib.request, "urlopen", raise_url_error)
    with pytest.raises(LightRAGClientError, match="Could not reach LightRAG") as err:
        urllib_transport("GET", url, {}, None, 5.0)
    assert "Start it with: python scripts/lightrag_server.py" in str(err.value)
    assert "connection refused" in str(err.value)


def test_sync_cli_dry_run_missing_key_and_fake_transport(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    module = _load_script("lightrag_sync")
    db = _create_db(
        tmp_path / "reels.db",
        [{"title": "TCS NQT", "summary": "Deadline soon", "caption": "Register"}],
    )
    state_path = tmp_path / "state" / "sync_state.json"

    assert module.main(["--db", str(db), "--state", str(state_path), "--dry-run"]) == 0
    dry_output = capsys.readouterr().out
    assert "reel 1: would insert (reelbrain-reel-1.md)" in dry_output
    assert "Dry run (server not contacted): 1 reels (would_insert=1)" in (dry_output)
    assert not state_path.exists()

    monkeypatch.delenv("LIGHTRAG_API_KEY", raising=False)
    missing_env = tmp_path / "missing.env"
    code = module.main(
        [
            "--db",
            str(db),
            "--state",
            str(state_path),
            "--env-file",
            str(missing_env),
        ]
    )
    assert code == 1
    assert "LightRAG API key not found" in capsys.readouterr().err

    env_file = tmp_path / "custom.env"
    env_file.write_text(
        "HOST='127.0.0.1'\nPORT='9621'\nLIGHTRAG_API_KEY='test-key'\n",
        encoding="utf-8",
    )
    fake = FakeLightRAG()
    created: dict[str, Any] = {}

    def factory(base_url: str, api_key: str, timeout_s: float = 60.0):
        created.update(base_url=base_url, api_key=api_key, timeout_s=timeout_s)
        clock = FakeTime()
        return LightRAGClient(
            base_url,
            api_key,
            timeout_s=timeout_s,
            transport=fake.transport,
            sleep=clock.sleep,
            clock=clock.clock,
        )

    monkeypatch.setattr(module, "LightRAGClient", factory)
    base_args = [
        "--db",
        str(db),
        "--state",
        str(state_path),
        "--env-file",
        str(env_file),
        "--poll-interval",
        "0.1",
    ]
    assert module.main(base_args) == 0
    sync_output = capsys.readouterr().out
    assert created == {
        "base_url": "http://127.0.0.1:9621",
        "api_key": "test-key",
        "timeout_s": 60.0,
    }
    assert "reel 1: inserted (reelbrain-reel-1.md) doc=doc-1" in sync_output
    assert "Synced: 1 reels (inserted=1)" in sync_output
    assert "test-key" not in sync_output

    assert module.main([*base_args, "--base-url", "http://127.0.0.1:9999/"]) == 0
    rerun_output = capsys.readouterr().out
    assert created["base_url"] == "http://127.0.0.1:9999"
    assert "reel 1: unchanged (reelbrain-reel-1.md) doc=doc-1" in rerun_output
    assert "Synced: 1 reels (unchanged=1)" in rerun_output
    assert fake.inserts == 1
