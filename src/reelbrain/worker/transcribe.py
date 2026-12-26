"""Groq-first transcription with lazy local Whisper fallback."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx


@dataclass(frozen=True)
class Transcription:
    text: str
    language: str | None
    provider: str


def _groq_transcriber(
    audio_path: Path,
    api_key: str,
    model: str,
) -> dict[str, Any]:
    with audio_path.open("rb") as audio:
        response = httpx.post(
            "https://api.groq.com/openai/v1/audio/transcriptions",
            headers={"Authorization": f"Bearer {api_key}"},
            files={"file": (audio_path.name, audio, "audio/wav")},
            data={"model": model, "response_format": "verbose_json"},
            timeout=120,
        )
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, dict):
        raise RuntimeError("Groq returned an invalid transcription response")
    return payload


def _local_factory(model: str, device: str, compute_type: str) -> Any:
    from faster_whisper import WhisperModel

    return WhisperModel(model, device=device, compute_type=compute_type)


def _local_transcribe(
    audio_path: Path,
    *,
    model_factory: Callable[[], Any],
) -> tuple[str, str | None]:
    model = model_factory()
    segments, info = model.transcribe(audio_path, vad_filter=True, beam_size=1)
    text = " ".join(
        segment.text.strip()
        for segment in segments
        if getattr(segment, "text", "").strip()
    )
    return text, getattr(info, "language", None)


def transcribe_audio(
    audio_path: Path | str,
    *,
    provider: str = "groq",
    groq_api_key: str | None = None,
    groq_model: str = "whisper-large-v3-turbo",
    local_model: str = "base",
    device: str = "cpu",
    compute_type: str = "int8",
    groq_transcriber: Callable[[Path, str, str], dict[str, Any]] | None = None,
    local_model_factory: Callable[[], Any] | None = None,
) -> Transcription:
    """Transcribe audio, loading faster-whisper only when fallback is needed."""
    path = Path(audio_path)
    if provider == "groq" and groq_api_key:
        try:
            call_groq = groq_transcriber or _groq_transcriber
            payload = call_groq(path, groq_api_key, groq_model)
            return Transcription(
                text=str(payload.get("text") or "").strip(),
                language=payload.get("language"),
                provider="groq",
            )
        except (OSError, RuntimeError, ValueError, httpx.HTTPError):
            pass

    factory = local_model_factory or (
        lambda: _local_factory(local_model, device, compute_type)
    )
    text, language = _local_transcribe(path, model_factory=factory)
    return Transcription(text=text, language=language, provider="local")
