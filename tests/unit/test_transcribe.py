from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from reelbrain.worker.transcribe import Transcription, transcribe_audio


def test_groq_success_does_not_load_local_model(tmp_path: Path) -> None:
    local_loads: list[str] = []

    result = transcribe_audio(
        tmp_path / "audio.wav",
        provider="groq",
        groq_api_key="key",
        groq_transcriber=lambda path, key, model: {
            "text": "hello from Groq",
            "language": "en",
        },
        local_model_factory=lambda: local_loads.append("loaded"),
    )

    assert result == Transcription("hello from Groq", "en", "groq")
    assert local_loads == []


def test_groq_failure_lazily_falls_back_to_local_with_vad(tmp_path: Path) -> None:
    calls: list[dict] = []

    class FakeModel:
        def transcribe(self, path, **kwargs):
            calls.append(kwargs)
            return (
                [SimpleNamespace(text=" नमस्ते "), SimpleNamespace(text="world")],
                SimpleNamespace(language="hi"),
            )

    result = transcribe_audio(
        tmp_path / "audio.wav",
        provider="groq",
        groq_api_key="key",
        groq_transcriber=lambda *_: (_ for _ in ()).throw(RuntimeError("rate limited")),
        local_model_factory=lambda: FakeModel(),
    )

    assert result == Transcription("नमस्ते world", "hi", "local")
    assert calls == [{"vad_filter": True, "beam_size": 1}]


def test_silent_local_audio_returns_empty_text(tmp_path: Path) -> None:
    class SilentModel:
        def transcribe(self, path, **kwargs):
            return ([], SimpleNamespace(language="en"))

    result = transcribe_audio(
        tmp_path / "audio.wav",
        provider="local",
        local_model_factory=lambda: SilentModel(),
    )

    assert result == Transcription("", "en", "local")
