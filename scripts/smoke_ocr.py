"""Check OCR-only enrichment on one reel without retaining its media."""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from datetime import date
from pathlib import Path
from typing import Any

from reelbrain.config import Settings, load_config
from reelbrain.llm.postprocess import postprocess
from reelbrain.llm.prompt import build_prompt
from reelbrain.llm.providers import LLMProviderClient
from reelbrain.llm.schema import parse_enrichment
from reelbrain.worker.downloaders import DEFAULT_SLEEP_REQUEST_S
from reelbrain.worker.extract import (
    ExtractError,
    Metadata,
    extract_media,
    fetch_metadata,
)
from reelbrain.worker.transcribe import transcribe_audio


def _safe_print(text: str) -> None:
    """Print even when the host console cannot encode overlay or model text."""
    try:
        print(text)
    except UnicodeEncodeError:
        encoding = getattr(sys.stdout, "encoding", None) or "ascii"
        safe = text.encode(encoding, errors="replace").decode(
            encoding, errors="replace"
        )
        print(safe)


def _configure_console() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except (OSError, ValueError):
                pass


def _provider(settings: Settings) -> tuple[str, Any, str]:
    for name in settings.llm.order:
        if name == "ollama":
            continue
        config = settings.llm.providers.get(name)
        if config is None or not config.key_env:
            continue
        key = os.getenv(config.key_env, "").strip()
        if not key or config.model.startswith("<"):
            continue
        base_url = config.base_url
        if base_url.startswith("${") and base_url.endswith("}"):
            base_url = os.getenv(base_url[2:-1], "")
        if not base_url:
            continue
        return name, config, key
    raise RuntimeError(
        "No configured Groq, Gemini, or OpenRouter provider is available; "
        "check the local .env and config.yaml without sharing their contents."
    )


async def run_ocr_smoke(
    url: str,
    settings: Settings,
    *,
    provider_factory=LLMProviderClient,
    metadata_fetcher=fetch_metadata,
    media_extractor=extract_media,
    cookies_file: str | Path | None = None,
    video_file: str | Path | None = None,
) -> dict[str, Any]:
    """OCR-enrich a reel URL, or use OCR plus transcription from a local video."""
    name, provider_config, key = _provider(settings)
    cookie_path = cookies_file or settings.pipeline.cookies_file
    if video_file is not None:
        metadata = Metadata(None, None, None, None)
    else:
        try:
            metadata = metadata_fetcher(
                url,
                timeout_s=settings.pipeline.ytdlp_timeout_s,
                cookies_from_browser=settings.pipeline.cookies_from_browser,
                cookies_file=str(cookie_path) if cookie_path else None,
            )
        except ExtractError as error:
            _safe_print(
                f"Metadata unavailable ({error.reason}); continuing with media."
            )
            metadata = Metadata(None, None, None, None)

    transcriber = None
    if video_file is not None:

        def transcriber(audio: Path) -> str:
            return transcribe_audio(
                audio,
                provider=settings.transcribe.provider,
                groq_api_key=os.getenv("GROQ_API_KEY"),
                groq_model=settings.transcribe.groq_model,
                local_model=settings.transcribe.model,
                device=settings.transcribe.device,
                compute_type=settings.transcribe.compute_type,
            )

    media = media_extractor(
        url,
        job_id="ocr-smoke",
        temp_root=settings.app.data_dir / "tmp",
        interval_s=settings.pipeline.keyframe_interval_s,
        timeout_s=settings.pipeline.ytdlp_timeout_s,
        cookies_from_browser=settings.pipeline.cookies_from_browser,
        cookies_file=str(cookie_path) if cookie_path else None,
        local_video=video_file,
        transcriber=transcriber,
        ocr_enabled=settings.pipeline.ocr_enabled,
        max_frames_for_ocr=settings.pipeline.max_frames_for_ocr,
        confidence_threshold=settings.pipeline.ocr_confidence_threshold,
        download_backend=getattr(settings.pipeline, "download_backend", "yt-dlp"),
        instaloader_fallback=getattr(settings.pipeline, "instaloader_fallback", True),
        gallerydl_sleep_request_s=getattr(
            settings.pipeline,
            "gallerydl_sleep_request_s",
            DEFAULT_SLEEP_REQUEST_S,
        ),
    )
    if not media.frame_text.strip():
        raise RuntimeError(
            "OCR found no readable on-screen text. Try a reel with larger, "
            "clearer overlays."
        )

    today = date.today()
    categories = [
        {"key": item.key, "description": item.description}
        for item in settings.categories
    ]
    system, user = build_prompt(
        categories=categories,
        today=today.isoformat(),
        upload_date=metadata.upload_date,
        author=metadata.author,
        duration_s=metadata.duration_s,
        caption=metadata.caption if video_file is not None else "",
        transcript=getattr(media, "transcript", "") if video_file is not None else "",
        frame_text=media.frame_text,
    )
    client = provider_factory(
        name,
        provider_config.model,
        api_key=key,
        base_url=provider_config.base_url,
        fallback_models=provider_config.fallback_models,
        extra_body=getattr(provider_config, "extra_body", {}),
    )
    result = await client.complete(
        system,
        user,
        json_mode=provider_config.json_mode,
        max_tokens=settings.llm.max_output_tokens,
        temperature=settings.llm.temperature,
    )
    processed = postprocess(
        parse_enrichment(result.text),
        categories=[item.key for item in settings.categories],
        today=today,
        upload_date=(
            date.fromisoformat(metadata.upload_date) if metadata.upload_date else None
        ),
    )
    enrichment = processed.enrichment
    _safe_print(f"Provider: {name}")
    _safe_print(f"Title: {enrichment.title}")
    _safe_print(f"Summary: {enrichment.summary}")
    _safe_print(f"Category: {enrichment.category}")
    _safe_print(f"Tags: {', '.join(enrichment.tags)}")
    source_language = getattr(media, "source_language", None)
    if source_language:
        _safe_print(f"Source language: {source_language}")
    return enrichment.model_dump()


def main() -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Check a reel with on-screen text using OCR and one configured provider."
        )
    )
    parser.add_argument("url", help="One public Instagram reel URL")
    parser.add_argument("--config", type=Path, default=Path("config.yaml"))
    parser.add_argument(
        "--cookies-file",
        type=Path,
        help="Local yt-dlp cookies file (never printed or uploaded by this script)",
    )
    parser.add_argument(
        "--video-file",
        type=Path,
        help=(
            "Use a previously downloaded local video; skips Instagram metadata/download"
        ),
    )
    args = parser.parse_args()
    _configure_console()
    try:
        settings = load_config(config_path=args.config)
        asyncio.run(
            run_ocr_smoke(
                args.url,
                settings,
                cookies_file=args.cookies_file,
                video_file=args.video_file,
            )
        )
    except Exception as error:
        _safe_print(
            f"OCR smoke check failed ({type(error).__name__}). "
            "Review the local configuration and logs; do not share secrets."
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
