from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest


def _load_doctor():
    path = Path(__file__).parents[2] / "scripts" / "doctor.py"
    spec = importlib.util.spec_from_file_location("doctor", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_placeholder_detection() -> None:
    doctor = _load_doctor()

    assert doctor._placeholder("<fill from provider console>")
    assert doctor._placeholder("<optional local model tag>")
    assert not doctor._placeholder("openai/gpt-oss-120b")


def test_sqlite_fts_probe() -> None:
    doctor = _load_doctor()

    assert doctor._sqlite_fts_available()


def test_sqlite_vec_probe_uses_package_loader(monkeypatch) -> None:
    import reelbrain.db.connection as connection_module

    doctor = _load_doctor()
    calls: list[object] = []

    def fake_load(connection):
        calls.append(connection)
        return True

    monkeypatch.setattr(connection_module, "_load_sqlite_vec", fake_load)
    assert doctor._sqlite_vec_available() is True
    assert len(calls) == 1

    monkeypatch.setattr(connection_module, "_load_sqlite_vec", lambda _c: False)
    assert doctor._sqlite_vec_available() is False


def test_cloud_provider_key_detection_uses_configured_order() -> None:
    doctor = _load_doctor()
    config = {
        "llm": {
            "order": ["groq", "gemini", "openrouter", "nvidia", "ollama"],
            "providers": {
                "groq": {
                    "key_env": "GROQ_API_KEY",
                    "model": "m",
                    "base_url": "https://groq.test/v1",
                },
                "gemini": {
                    "key_env": "GEMINI_API_KEY",
                    "model": "m",
                    "base_url": "https://gemini.test/v1",
                },
                "openrouter": {
                    "key_env": "OPENROUTER_API_KEY",
                    "model": "m",
                    "base_url": "https://openrouter.test/v1",
                },
                "nvidia": {
                    "key_env": "NVIDIA_API_KEY",
                    "model": "m",
                    "base_url": "https://nvidia.test/v1",
                },
                "ollama": {
                    "key_env": None,
                    "model": "<optional local model tag>",
                    "base_url": "${OLLAMA_BASE_URL}",
                },
            },
        }
    }
    expected = [
        "GROQ_API_KEY",
        "GEMINI_API_KEY",
        "OPENROUTER_API_KEY",
        "NVIDIA_API_KEY",
    ]
    assert doctor._cloud_provider_key_names(config) == expected
    present, names = doctor._provider_keys_present(
        config, {"NVIDIA_API_KEY": "nvapi-test"}
    )
    assert present is True
    assert names == expected
    assert (
        doctor._provider_keys_present(
            config, {"GROQ_API_KEY": "<fill from provider console>"}
        )[0]
        is False
    )
    assert doctor._provider_keys_present(config, {})[0] is False


def test_doctor_loads_repo_environment(monkeypatch, tmp_path) -> None:
    doctor = _load_doctor()
    env_file = tmp_path / ".env"
    env_file.write_text("GROQ_API_KEY=test-key\n", encoding="utf-8")
    monkeypatch.setattr(doctor, "ROOT", tmp_path)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)

    doctor.load_dotenv(env_file, override=False)

    assert doctor.os.getenv("GROQ_API_KEY") == "test-key"


def test_module_installed_helper() -> None:
    doctor = _load_doctor()

    assert doctor._module_installed("json")
    assert not doctor._module_installed("reelbrain_missing_module_for_test")


@pytest.mark.parametrize("available", [True, False])
def test_doctor_reports_optional_download_backends_as_warn_only(
    monkeypatch, capsys, available: bool
) -> None:
    doctor = _load_doctor()
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:abcdefghijklmnopqrstuvwxyz")
    monkeypatch.setenv("ALLOWED_TELEGRAM_USER_ID", "42")
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    config = {
        "llm": {
            "order": ["groq"],
            "providers": {
                "groq": {
                    "key_env": "GROQ_API_KEY",
                    "model": "openai/gpt-oss-120b",
                    "base_url": "https://groq.invalid/v1",
                }
            },
        }
    }
    monkeypatch.setattr(doctor, "_load_config", lambda: config)
    monkeypatch.setattr(doctor, "_tool_version", lambda command: f"{command} 1.0")
    monkeypatch.setattr(doctor, "_sqlite_fts_available", lambda: True)
    monkeypatch.setattr(doctor, "_writable_data_dir", lambda: True)
    monkeypatch.setattr(
        doctor, "_telegram_token_check", lambda token: (True, "getMe succeeded")
    )
    monkeypatch.setattr(doctor, "_sqlite_vec_available", lambda: True)
    monkeypatch.setattr(
        doctor,
        "_module_installed",
        lambda name: available and name == "instaloader",
    )
    real_which = doctor.shutil.which

    def fake_which(command: str):
        if command == "gallery-dl":
            return r"C:\tools\gallery-dl.exe" if available else None
        return real_which(command)

    monkeypatch.setattr(doctor.shutil, "which", fake_which)
    monkeypatch.setattr(doctor, "_process_memory_mb", lambda: 128.0)
    monkeypatch.setattr(doctor, "load_dotenv", lambda *args, **kwargs: False)

    code = doctor.run_checks()
    output = capsys.readouterr().out

    assert code == 0
    assert "FAIL" not in output
    if available:
        assert "PASS  gallery-dl:" in output
        assert "PASS  instaloader:" in output
    else:
        assert "WARN  gallery-dl:" in output
        assert "WARN  instaloader:" in output
