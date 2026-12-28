"""Incremental, retry-aware processing pipeline."""

from __future__ import annotations

import json
import logging
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from reelbrain.db.reels import ReelsRepository
from reelbrain.languages import normalize_language
from reelbrain.llm.prompt import build_prompt
from reelbrain.search.embed import Embedder
from reelbrain.search.vector import VectorBackend
from reelbrain.worker.downloaders import DEFAULT_SLEEP_REQUEST_S
from reelbrain.worker.extract import MediaResult, extract_media

LOGGER = logging.getLogger(__name__)


def make_enrichment_step(router, categories, *, run_async=None):
    """Adapt the async LLM router to the synchronous worker pipeline."""

    execute = run_async
    if execute is None:
        import asyncio

        execute = asyncio.run

    def enrich(row: sqlite3.Row) -> dict[str, Any]:
        category_data = [
            {"key": item.key, "description": item.description} for item in categories
        ]
        upload_date = row["upload_date"]
        upload_value = date.fromisoformat(upload_date[:10]) if upload_date else None
        system, user = build_prompt(
            categories=category_data,
            today=date.today().isoformat(),
            upload_date=upload_date,
            author=row["author"],
            duration_s=row["duration_s"],
            caption=row["caption"],
            transcript=row["transcript"],
            frame_text=row["frame_text"],
        )
        awaitable = router.enrich(
            system,
            user,
            categories=[item["key"] for item in category_data],
            caption=row["caption"] or "",
            upload_date=upload_value,
        )
        processed, provider = execute(awaitable)
        values = processed.enrichment.model_dump()
        values["llm_provider"] = provider
        return values

    return enrich


def make_index_step(
    embedder: Embedder,
    backend: VectorBackend,
    category_labels: dict[str, str] | None = None,
):
    def index(row: sqlite3.Row) -> None:
        vector = embedder.embed(
            dict(row), category_label=(category_labels or {}).get(row["category"])
        )
        backend.upsert(row["id"], vector)

    return index


def make_media_step(
    settings: Any,
    temp_root: Path | str,
    *,
    runner: Callable[..., Any] | None = None,
    ocr_extractor: Callable[..., str] | None = None,
    transcriber: Callable[[Path], Any] | None = None,
    instaloader_downloader: Callable[..., Any] | None = None,
    downloads_dir: Path | str | None = None,
    transcripts_dir: Path | str | None = None,
) -> Callable[[sqlite3.Row], MediaResult]:
    """Build the configured media extraction, OCR, and artifact persistence step."""
    pipeline_config = settings.pipeline
    data_dir = Path(settings.app.data_dir)
    download_root = (
        Path(downloads_dir) if downloads_dir is not None else data_dir / "downloads"
    )
    transcript_root = (
        Path(transcripts_dir)
        if transcripts_dir is not None
        else data_dir / "transcripts"
    )

    def process(row: sqlite3.Row) -> MediaResult:
        keys = row.keys() if hasattr(row, "keys") else ()
        artifact_name = row["shortcode"] if "shortcode" in keys else str(row["id"])
        return extract_media(
            row["url"],
            job_id=row["id"],
            temp_root=temp_root,
            interval_s=pipeline_config.keyframe_interval_s,
            timeout_s=pipeline_config.ytdlp_timeout_s,
            runner=runner,
            ocr_enabled=pipeline_config.ocr_enabled,
            max_frames_for_ocr=pipeline_config.max_frames_for_ocr,
            confidence_threshold=pipeline_config.ocr_confidence_threshold,
            ocr_extractor=ocr_extractor,
            transcriber=transcriber,
            cookies_from_browser=pipeline_config.cookies_from_browser,
            cookies_file=pipeline_config.cookies_file,
            download_backend=getattr(pipeline_config, "download_backend", "yt-dlp"),
            instaloader_fallback=getattr(pipeline_config, "instaloader_fallback", True),
            gallerydl_sleep_request_s=getattr(
                pipeline_config,
                "gallerydl_sleep_request_s",
                DEFAULT_SLEEP_REQUEST_S,
            ),
            instaloader_downloader=instaloader_downloader,
            downloads_dir=download_root,
            transcripts_dir=transcript_root,
            artifact_name=artifact_name,
        )

    return process


class RetryableError(RuntimeError):
    """An external or temporary failure that should be retried."""


class FatalError(RuntimeError):
    """A non-retryable pipeline failure."""


@dataclass(frozen=True)
class PipelineResult:
    state: str


def run_pipeline(
    connection: sqlite3.Connection,
    reel_id: int,
    *,
    metadata: Callable[[sqlite3.Row], dict[str, Any]] | None = None,
    media: Callable[[sqlite3.Row], Any] | None = None,
    transcribe: Callable[[sqlite3.Row], str] | None = None,
    ocr: Callable[[sqlite3.Row], str] | None = None,
    enrich: Callable[[sqlite3.Row], dict[str, Any]] | None = None,
    index: Callable[[sqlite3.Row], None] | None = None,
    after_index: Callable[[int], None] | None = None,
    card: Callable[[sqlite3.Row], None] | None = None,
) -> PipelineResult:
    """Run available steps, committing each durable result before the next step."""
    reels = ReelsRepository(connection)
    row = reels.get_by_id(reel_id)
    if row is None:
        raise FatalError(f"reel {reel_id} does not exist")

    first_error: RetryableError | None = None
    metadata_error: RetryableError | None = None
    if metadata and (not row["author"] or not row["caption"]):
        try:
            values = metadata(row)
            reels.update_fields(
                reel_id,
                {
                    key: value
                    for key, value in values.items()
                    if value is not None
                    and (not row[key] if key in row.keys() else True)
                },
            )
        except Exception as error:
            reels.update_fields(reel_id, {"processing_state": "partial"})
            metadata_error = RetryableError(str(error))

    for step, field in ((media, None), (transcribe, "transcript"), (ocr, "frame_text")):
        if not step:
            continue
        row = reels.get_by_id(reel_id)
        if field and row[field]:
            continue
        try:
            value = step(row)
            if field and value:
                reels.update_fields(reel_id, {field: value})
            elif step is media and getattr(value, "frame_text", ""):
                reels.update_fields(reel_id, {"frame_text": value.frame_text})
            if step is media and value is not None:
                media_fields = {
                    name: getattr(value, name)
                    for name in ("transcript", "source_language")
                    if getattr(value, name, None)
                }
                if media_fields.get("source_language"):
                    media_fields["source_language"] = normalize_language(
                        media_fields["source_language"]
                    )
                if media_fields:
                    reels.update_fields(reel_id, media_fields)
        except Exception as error:
            reels.update_fields(reel_id, {"processing_state": "partial"})
            if first_error is None:
                first_error = RetryableError(str(error))

    row = reels.get_by_id(reel_id)
    if enrich and any(row[field] for field in ("caption", "transcript", "frame_text")):
        try:
            values = enrich(row)
            for field in ("tags", "key_points", "action_items"):
                if isinstance(values.get(field), list):
                    values[field] = json.dumps(values[field], ensure_ascii=False)
            if "source_language" in values:
                normalized_language = normalize_language(values.get("source_language"))
                if normalized_language:
                    values["source_language"] = normalized_language
                else:
                    values.pop("source_language", None)
            reels.update_enrichment(reel_id, values)
        except Exception as error:
            reels.update_fields(reel_id, {"processing_state": "partial"})
            raise RetryableError(str(error)) from error
    elif enrich:
        title = f"Reel by {row['author']}" if row["author"] else "Untitled reel"
        reels.update_fields(reel_id, {"title": title, "processing_state": "partial"})
        if card:
            card(reels.get_by_id(reel_id))
        raise RetryableError("no usable text for enrichment")
    if index:
        index(reels.get_by_id(reel_id))
    state = "partial" if (metadata_error or first_error) else "complete"
    processed_at = (
        datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    )
    reels.update_fields(
        reel_id, {"processing_state": state, "processed_at": processed_at}
    )
    if after_index is not None:
        try:
            after_index(reel_id)
        except Exception:
            LOGGER.warning(
                "Post-index sync failed for reel %s; it can be retried with /sync",
                reel_id,
                exc_info=True,
            )
    if card:
        card(reels.get_by_id(reel_id))
    if first_error:
        raise first_error
    return PipelineResult(state)
