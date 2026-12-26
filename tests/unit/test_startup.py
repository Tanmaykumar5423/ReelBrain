from __future__ import annotations

from types import SimpleNamespace

from reelbrain.startup import startup_errors


def test_startup_checks_name_missing_tools_and_cloud_key_remediation():
    provider = SimpleNamespace(
        key_env="GROQ_API_KEY", model="model", base_url="https://example.test"
    )
    settings = SimpleNamespace(
        categories=["ai"],
        llm=SimpleNamespace(order=["groq"], providers={"groq": provider}),
    )
    errors = startup_errors(settings, environ={}, which=lambda _name: None)
    assert len(errors) == 3
    assert any("ffmpeg" in error and "PATH" in error for error in errors)
    assert any("yt-dlp" in error and "PATH" in error for error in errors)
    assert any("LLM" in error and "key" in error for error in errors)


def test_startup_accepts_configured_free_provider_and_tools():
    provider = SimpleNamespace(
        key_env="GEMINI_API_KEY", model="gemini-free", base_url="https://example.test"
    )
    settings = SimpleNamespace(
        categories=["ai"],
        llm=SimpleNamespace(order=["gemini"], providers={"gemini": provider}),
    )
    errors = startup_errors(
        settings,
        environ={"GEMINI_API_KEY": "test-value"},
        which=lambda name: f"C:/tools/{name}.exe",
    )
    assert errors == []


def test_placeholder_key_and_ollama_do_not_count_as_usable():
    provider = SimpleNamespace(
        key_env=None, model="<optional local model tag>", base_url="${OLLAMA_BASE_URL}"
    )
    settings = SimpleNamespace(
        categories=["ai"],
        llm=SimpleNamespace(order=["ollama"], providers={"ollama": provider}),
    )
    errors = startup_errors(settings, environ={}, which=lambda name: name)
    assert len(errors) == 1
    assert "No configured cloud LLM" in errors[0]
