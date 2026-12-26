from __future__ import annotations

from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest
from scripts.smoke_ocr import run_ocr_smoke

from reelbrain.worker.extract import ExtractError


def settings():
    provider = SimpleNamespace(
        key_env="TEST_REELBRAIN_KEY",
        model="free-model",
        base_url="https://provider.invalid/v1",
        fallback_models=[],
        json_mode="json_object",
    )
    return SimpleNamespace(
        llm=SimpleNamespace(
            order=["groq"],
            providers={"groq": provider},
            max_output_tokens=100,
            temperature=0,
        ),
        pipeline=SimpleNamespace(
            ytdlp_timeout_s=10,
            cookies_from_browser=None,
            cookies_file=None,
            keyframe_interval_s=2,
            ocr_enabled=True,
            max_frames_for_ocr=8,
            ocr_confidence_threshold=0.6,
        ),
        app=SimpleNamespace(data_dir=Path("temporary-data")),
        transcribe=SimpleNamespace(
            provider="groq",
            model="base",
            device="cpu",
            compute_type="int8",
            groq_model="whisper-large-v3-turbo",
        ),
        categories=[SimpleNamespace(key="career", description="Jobs and internships")],
    )


def test_safe_print_survives_an_ascii_only_console(monkeypatch) -> None:
    from scripts import smoke_ocr

    class AsciiOnly:
        encoding = "ascii"

        def __init__(self) -> None:
            self.written: list[str] = []

        def write(self, text: str) -> int:
            text.encode("ascii")
            self.written.append(text)
            return len(text)

        def flush(self) -> None:
            pass

    stream = AsciiOnly()
    monkeypatch.setattr(smoke_ocr.sys, "stdout", stream)
    smoke_ocr._safe_print("Title: café 🚀")

    assert "".join(stream.written).startswith("Title: caf")
    assert "?" in "".join(stream.written)


@pytest.mark.asyncio
async def test_ocr_smoke_sends_only_overlay_text_to_provider(monkeypatch, capsys):
    monkeypatch.setenv("TEST_REELBRAIN_KEY", "must-not-be-printed")
    calls = {}

    def metadata_fetcher(*_args, **kwargs):
        calls["metadata_kwargs"] = kwargs
        return SimpleNamespace(
            author="creator", upload_date=date.today().isoformat(), duration_s=20
        )

    def media_extractor(*_args, **kwargs):
        calls["media_kwargs"] = kwargs
        return SimpleNamespace(frame_text="Applications close on Friday")

    class Provider:
        def __init__(self, name, model, **kwargs):
            calls["provider"] = (name, model, kwargs)

        async def complete(self, system, user, **kwargs):
            calls["prompt"] = (system, user, kwargs)
            return SimpleNamespace(
                text=(
                    '{"title":"Internship deadline",'
                    '"summary":"Apply by the stated date.",'
                    '"category":"career","tags":["internship"],'
                    '"deadline":null}'
                )
            )

    result = await run_ocr_smoke(
        "https://www.instagram.com/reel/OVERLAY/",
        settings(),
        provider_factory=Provider,
        metadata_fetcher=metadata_fetcher,
        media_extractor=media_extractor,
        cookies_file="cookies.txt",
    )

    assert result["category"] == "career"
    assert "Applications close on Friday" in calls["prompt"][1]
    assert "CAPTION:\n(none)" in calls["prompt"][1]
    assert "TRANSCRIPT:\n(none)" in calls["prompt"][1]
    assert calls["metadata_kwargs"]["cookies_file"] == "cookies.txt"
    assert calls["media_kwargs"]["cookies_file"] == "cookies.txt"
    assert calls["media_kwargs"]["download_backend"] == "yt-dlp"
    assert calls["media_kwargs"]["instaloader_fallback"] is True
    assert calls["media_kwargs"]["gallerydl_sleep_request_s"] == "5.0-8.0"
    output = capsys.readouterr().out
    assert "Apply by the stated date." in output
    assert "must-not-be-printed" not in output


@pytest.mark.asyncio
async def test_ocr_smoke_skips_provider_when_no_overlay_text(monkeypatch):
    monkeypatch.setenv("TEST_REELBRAIN_KEY", "secret")
    provider_calls = []

    with pytest.raises(RuntimeError, match="OCR found no readable"):
        await run_ocr_smoke(
            "https://www.instagram.com/reel/EMPTY/",
            settings(),
            provider_factory=lambda *args, **kwargs: provider_calls.append(args),
            metadata_fetcher=lambda *_args, **_kwargs: SimpleNamespace(
                author=None, upload_date=None, duration_s=None
            ),
            media_extractor=lambda *_args, **_kwargs: SimpleNamespace(frame_text=""),
        )

    assert provider_calls == []


@pytest.mark.asyncio
async def test_metadata_failure_does_not_block_ocr_enrichment(monkeypatch, capsys):
    monkeypatch.setenv("TEST_REELBRAIN_KEY", "test-key")
    provider_calls = []

    class Provider:
        def __init__(self, *_args, **_kwargs):
            pass

        async def complete(self, *_args, **_kwargs):
            provider_calls.append(True)
            return SimpleNamespace(
                text='{"title":"Useful overlay","summary":"A clear tip.",'
                '"category":"career","tags":["internship"]}'
            )

    def metadata_failure(*_args, **_kwargs):
        raise ExtractError("blocked", "sensitive upstream message")

    result = await run_ocr_smoke(
        "https://www.instagram.com/reel/OVERLAY/",
        settings(),
        provider_factory=Provider,
        metadata_fetcher=metadata_failure,
        media_extractor=lambda *_args, **_kwargs: SimpleNamespace(
            frame_text="Internship applications are open"
        ),
    )
    assert result["title"] == "Useful overlay"
    assert provider_calls == [True]
    output = capsys.readouterr().out
    assert "Metadata unavailable (blocked)" in output
    assert "sensitive upstream message" not in output


@pytest.mark.asyncio
async def test_local_video_mode_skips_metadata_and_uses_transcript(monkeypatch):
    monkeypatch.setenv("TEST_REELBRAIN_KEY", "test-key")
    calls = {}

    class Provider:
        def __init__(self, *_args, **_kwargs):
            pass

        async def complete(self, system, user, **_kwargs):
            calls["prompt"] = user
            return SimpleNamespace(
                text='{"title":"Marketing internship","summary":"A career story.",'
                '"category":"career","tags":["marketing"]}'
            )

    def metadata_must_not_run(*_args, **_kwargs):
        raise AssertionError("local video mode must skip metadata lookup")

    def media(_url, **kwargs):
        calls["media"] = kwargs
        return SimpleNamespace(
            frame_text="ProjectClay Marketing",
            transcript="I learned communication and SOPs during my internship.",
            source_language="en",
        )

    await run_ocr_smoke(
        "https://www.instagram.com/reel/LOCAL/",
        settings(),
        provider_factory=Provider,
        metadata_fetcher=metadata_must_not_run,
        media_extractor=media,
        video_file="already-downloaded.mp4",
    )
    assert calls["media"]["local_video"] == "already-downloaded.mp4"
    assert "I learned communication and SOPs" in calls["prompt"]


@pytest.mark.asyncio
async def test_ocr_smoke_passes_configured_download_settings(monkeypatch):
    monkeypatch.setenv("TEST_REELBRAIN_KEY", "test-key")
    calls = {}
    configured = settings()
    configured.pipeline.download_backend = "gallery-dl"
    configured.pipeline.instaloader_fallback = False
    configured.pipeline.gallerydl_sleep_request_s = "6"

    class Provider:
        def __init__(self, *_args, **_kwargs):
            pass

        async def complete(self, *_args, **_kwargs):
            return SimpleNamespace(
                text='{"title":"Overlay","summary":"Useful overlay.",'
                '"category":"career","tags":["internship"]}'
            )

    def media(_url, **kwargs):
        calls.update(kwargs)
        return SimpleNamespace(frame_text="Applications are open")

    await run_ocr_smoke(
        "https://www.instagram.com/reel/OVERLAY/",
        configured,
        provider_factory=Provider,
        metadata_fetcher=lambda *_args, **_kwargs: SimpleNamespace(
            author=None, upload_date=None, duration_s=None
        ),
        media_extractor=media,
    )
    assert calls["download_backend"] == "gallery-dl"
    assert calls["instaloader_fallback"] is False
    assert calls["gallerydl_sleep_request_s"] == "6"
