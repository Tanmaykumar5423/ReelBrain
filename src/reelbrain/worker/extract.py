"""Metadata extraction through yt-dlp."""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from reelbrain.languages import normalize_language
from reelbrain.worker.downloaders import (
    DEFAULT_SLEEP_REQUEST_S,
    DownloadError,
    download_with_gallerydl,
    download_with_instaloader,
    download_with_ytdlp,
    failure_reason,
    instaloader_failure_reason,
    load_netscape_cookies,
    shortcode_from_url,
)

Runner = Callable[..., subprocess.CompletedProcess[str]]


@dataclass(frozen=True)
class Metadata:
    caption: str | None
    author: str | None
    upload_date: str | None
    duration_s: float | None


class ExtractError(RuntimeError):
    """A typed yt-dlp extraction failure."""

    def __init__(self, reason: str, message: str) -> None:
        super().__init__(message)
        self.reason = reason


@dataclass(frozen=True)
class MediaResult:
    has_video: bool
    audio_created: bool
    frame_count: int
    frame_text: str = ""
    transcript: str = ""
    source_language: str | None = None


def _default_runner(**kwargs: Any) -> subprocess.CompletedProcess[str]:
    return subprocess.run(**kwargs)


def _failure_reason(stderr: str) -> str:
    return failure_reason(stderr)


def _upload_date(value: object) -> str | None:
    text = str(value or "")
    if len(text) != 8 or not text.isdigit():
        return None
    try:
        return datetime.strptime(text, "%Y%m%d").date().isoformat()
    except ValueError:
        return None


_ARTIFACT_UNSAFE_RE = re.compile(r"[^A-Za-z0-9._-]+")


def _artifact_stem(artifact_name: str | None, fallback: object) -> str:
    raw = str(artifact_name if artifact_name is not None else fallback).strip()
    stem = _ARTIFACT_UNSAFE_RE.sub("_", raw).strip("._")
    return stem or _ARTIFACT_UNSAFE_RE.sub("_", str(fallback)).strip("._") or "reel"


def _atomic_copy(source: Path, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(f".{target.name}.tmp")
    try:
        shutil.copyfile(source, temporary)
        os.replace(temporary, target)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise


def _atomic_write_text(target: Path, content: str) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(f".{target.name}.tmp")
    try:
        temporary.write_text(content, encoding="utf-8")
        os.replace(temporary, target)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise


def _persist_video(video: Path, downloads_dir: Path | str, stem: str) -> Path:
    suffix = video.suffix.lower() or ".mp4"
    target = Path(downloads_dir) / f"{stem}{suffix}"
    if video.resolve() == target.resolve():
        return target
    _atomic_copy(video, target)
    return target


def _persist_transcript(
    transcript: str,
    *,
    transcripts_dir: Path | str,
    stem: str,
    source_url: str,
    source_language: str | None,
    provider: str | None,
    video_path: Path | None,
) -> Path:
    body = transcript.strip()
    target = Path(transcripts_dir) / f"{stem}.txt"
    metadata_path = Path(transcripts_dir) / f"{stem}.json"
    _atomic_write_text(target, f"{body}\n")
    metadata = {
        "shortcode": stem,
        "source_url": source_url,
        "video_file": str(video_path) if video_path is not None else None,
        "transcript_file": str(target),
        "language": normalize_language(source_language),
        "provider": provider,
        "characters": len(body),
        "words": len(body.split()),
        "created_at": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
    }
    _atomic_write_text(
        metadata_path, json.dumps(metadata, ensure_ascii=False, indent=2) + "\n"
    )
    return target


def _fetch_metadata_ytdlp(
    url: str,
    *,
    timeout_s: int,
    cookies_from_browser: str | None,
    cookies_file: str | None,
    runner: Runner | None,
) -> Metadata:
    args = [
        "yt-dlp",
        "--dump-json",
        "--no-download",
        "--no-warnings",
        "--socket-timeout",
        str(timeout_s),
    ]
    if cookies_from_browser:
        args.extend(["--cookies-from-browser", cookies_from_browser])
    if cookies_file:
        args.extend(["--cookies", cookies_file])
    args.append(url)
    execute = runner or _default_runner
    try:
        completed = execute(
            args=args,
            capture_output=True,
            text=True,
            timeout=timeout_s,
        )
    except subprocess.TimeoutExpired as error:
        raise ExtractError("timeout", f"yt-dlp timed out for {url}") from error
    except OSError as error:
        raise ExtractError("failed", f"could not run yt-dlp for {url}") from error

    if completed.returncode != 0:
        reason = _failure_reason(completed.stderr or "")
        raise ExtractError(reason, completed.stderr.strip() or "yt-dlp failed")
    try:
        payload = json.loads(completed.stdout)
    except (TypeError, json.JSONDecodeError) as error:
        raise ExtractError("invalid_output", "yt-dlp returned invalid JSON") from error
    if not isinstance(payload, dict):
        raise ExtractError("invalid_output", "yt-dlp returned a non-object JSON value")

    duration = payload.get("duration")
    try:
        normalized_duration = float(duration) if duration is not None else None
    except (TypeError, ValueError):
        normalized_duration = None
    return Metadata(
        caption=payload.get("description") or None,
        author=payload.get("uploader") or payload.get("channel") or None,
        upload_date=_upload_date(payload.get("upload_date")),
        duration_s=normalized_duration,
    )


def fetch_instagram_metadata(
    url: str,
    *,
    cookies_file: str | None = None,
    timeout_s: float = 120.0,
) -> Metadata:
    """Fetch Instagram post metadata through instaloader when yt-dlp is blocked."""
    shortcode = shortcode_from_url(url)
    if shortcode is None:
        raise ExtractError(
            "unsupported_url",
            "could not determine the reel shortcode for instaloader",
        )
    try:
        import instaloader
    except ImportError as error:
        raise ExtractError(
            "unavailable",
            "instaloader is not installed; run: python -m pip install '.[download]'",
        ) from error
    try:
        loader = instaloader.Instaloader(
            sleep=True,
            quiet=True,
            download_pictures=False,
            download_videos=False,
            download_video_thumbnails=False,
            download_geotags=False,
            download_comments=False,
            save_metadata=False,
            compress_json=False,
            max_connection_attempts=2,
            request_timeout=float(timeout_s),
        )
        if cookies_file:
            cookie_values = load_netscape_cookies(cookies_file)
            if cookie_values:
                loader.context.update_cookies(cookie_values)
                session = getattr(loader.context, "_session", None)
                csrf_token = cookie_values.get("csrftoken")
                if session is not None and csrf_token:
                    session.headers.update({"X-CSRFToken": csrf_token})
        post = instaloader.Post.from_shortcode(loader.context, shortcode)
        caption = getattr(post, "caption", None)
        author = getattr(post, "owner_username", None)
        date_utc = getattr(post, "date_utc", None)
        upload_date = date_utc.date().isoformat() if hasattr(date_utc, "date") else None
        duration = getattr(post, "video_duration", None)
        try:
            duration_s = float(duration) if duration is not None else None
        except (TypeError, ValueError):
            duration_s = None
        return Metadata(
            caption=str(caption) if caption else None,
            author=str(author) if author else None,
            upload_date=upload_date,
            duration_s=duration_s,
        )
    except DownloadError as error:
        raise ExtractError(error.reason, str(error)) from error
    except Exception as error:
        reason = instaloader_failure_reason(error)
        raise ExtractError(
            reason, f"instaloader metadata failed ({type(error).__name__})"
        ) from error


def fetch_metadata(
    url: str,
    *,
    timeout_s: int = 120,
    cookies_from_browser: str | None = None,
    cookies_file: str | None = None,
    runner: Runner | None = None,
    instagram_fallback: bool = False,
) -> Metadata:
    """Run yt-dlp without downloading media and return normalized metadata.

    When ``instagram_fallback`` is enabled, an Instagram URL whose yt-dlp
    request fails is retried through instaloader.
    """
    try:
        return _fetch_metadata_ytdlp(
            url,
            timeout_s=timeout_s,
            cookies_from_browser=cookies_from_browser,
            cookies_file=cookies_file,
            runner=runner,
        )
    except ExtractError:
        if not instagram_fallback or shortcode_from_url(url) is None:
            raise
        return fetch_instagram_metadata(
            url,
            cookies_file=cookies_file,
            timeout_s=timeout_s,
        )


def _download_primary(
    url: str,
    job_dir: Path,
    *,
    backend: str,
    timeout_s: int,
    runner: Runner | None,
    cookies_from_browser: str | None,
    cookies_file: str | None,
    gallerydl_sleep_request_s: str,
) -> Path | None:
    if backend == "yt-dlp":
        return download_with_ytdlp(
            url,
            job_dir,
            timeout_s=timeout_s,
            runner=runner,
            cookies_from_browser=cookies_from_browser,
            cookies_file=cookies_file,
        )
    if backend == "gallery-dl":
        return download_with_gallerydl(
            url,
            job_dir,
            timeout_s=timeout_s,
            runner=runner,
            cookies_from_browser=cookies_from_browser,
            cookies_file=cookies_file,
            sleep_request_s=gallerydl_sleep_request_s,
        )
    raise DownloadError("invalid_config", f"unsupported download backend: {backend}")


def _run_instaloader_fallback(
    url: str,
    job_dir: Path,
    *,
    timeout_s: int,
    cookies_file: str | None,
    downloader: Callable[..., Path | str] | None,
) -> Path:
    fallback = downloader or download_with_instaloader
    try:
        downloaded = fallback(
            url,
            dest_dir=job_dir,
            cookies_file=cookies_file,
            timeout_s=timeout_s,
        )
    except DownloadError:
        raise
    except Exception as error:
        raise DownloadError(
            "failed", f"instaloader fallback failed ({type(error).__name__})"
        ) from error
    video = Path(downloaded)
    if not video.is_file() or video.stat().st_size == 0:
        raise DownloadError("empty_media", "instaloader fallback produced no video")
    return video


def extract_media(
    url: str,
    *,
    job_id: int | str,
    temp_root: Path | str,
    interval_s: float = 2,
    timeout_s: int = 120,
    runner: Runner | None = None,
    consumer: Callable[[Path, list[Path]], None] | None = None,
    ocr_enabled: bool = True,
    max_frames_for_ocr: int = 8,
    confidence_threshold: float = 0.6,
    ocr_extractor: Callable[..., str] | None = None,
    transcriber: Callable[[Path], Any] | None = None,
    cookies_from_browser: str | None = None,
    cookies_file: str | None = None,
    local_video: Path | str | None = None,
    download_backend: str = "yt-dlp",
    instaloader_fallback: bool = True,
    gallerydl_sleep_request_s: str = DEFAULT_SLEEP_REQUEST_S,
    instaloader_downloader: Callable[..., Path | str] | None = None,
    downloads_dir: Path | str | None = None,
    transcripts_dir: Path | str | None = None,
    artifact_name: str | None = None,
) -> MediaResult:
    """Download temp media and optionally persist the video and transcript."""
    if local_video is None and download_backend not in {"yt-dlp", "gallery-dl"}:
        raise DownloadError(
            "invalid_config", f"unsupported download backend: {download_backend}"
        )
    job_dir = Path(temp_root) / str(job_id)
    frames_dir = job_dir / "frames"
    execute = runner or _default_runner
    stem = _artifact_stem(artifact_name, job_id)
    persisted_video: Path | None = None
    try:
        job_dir.mkdir(parents=True, exist_ok=True)
        if local_video is not None:
            video = Path(local_video)
            if not video.is_file():
                raise FileNotFoundError("local video file does not exist")
        else:
            try:
                video = _download_primary(
                    url,
                    job_dir,
                    backend=download_backend,
                    timeout_s=timeout_s,
                    runner=runner,
                    cookies_from_browser=cookies_from_browser,
                    cookies_file=cookies_file,
                    gallerydl_sleep_request_s=gallerydl_sleep_request_s,
                )
            except DownloadError:
                if not instaloader_fallback or shortcode_from_url(url) is None:
                    raise
                video = _run_instaloader_fallback(
                    url,
                    job_dir,
                    timeout_s=timeout_s,
                    cookies_file=cookies_file,
                    downloader=instaloader_downloader,
                )
        if video is None:
            return MediaResult(False, False, 0)
        if downloads_dir is not None:
            persisted_video = _persist_video(video, downloads_dir, stem)
        audio = job_dir / "audio.wav"
        execute(
            args=[
                "ffmpeg",
                "-y",
                "-i",
                str(video),
                "-vn",
                "-ac",
                "1",
                "-ar",
                "16000",
                "-c:a",
                "pcm_s16le",
                str(audio),
            ],
            capture_output=True,
            text=True,
            timeout=timeout_s,
            check=True,
        )
        frames_dir.mkdir(parents=True, exist_ok=True)
        execute(
            args=[
                "ffmpeg",
                "-y",
                "-i",
                str(video),
                "-vf",
                f"fps=1/{interval_s},scale=720:-2",
                str(frames_dir / "%03d.jpg"),
            ],
            capture_output=True,
            text=True,
            timeout=timeout_s,
            check=True,
        )
        frames = sorted(frames_dir.glob("*.jpg"))
        frame_text = ""
        if ocr_enabled and frames and max_frames_for_ocr > 0:
            if ocr_extractor is None:
                from reelbrain.worker.ocr import extract_frame_text

                ocr_extractor = extract_frame_text
            try:
                frame_text = ocr_extractor(
                    frames,
                    max_frames=max_frames_for_ocr,
                    confidence_threshold=confidence_threshold,
                    logger=lambda message: logging.getLogger(__name__).warning(
                        "%s", message
                    ),
                )
            except Exception:
                logging.getLogger(__name__).exception("OCR failed for media frames")
        transcript = ""
        source_language = None
        transcription_provider = None
        if transcriber is not None and audio.exists():
            try:
                transcription = transcriber(audio)
                transcript = str(getattr(transcription, "text", transcription) or "")
                source_language = normalize_language(
                    getattr(transcription, "language", None)
                )
                transcription_provider = getattr(transcription, "provider", None)
            except Exception:
                logging.getLogger(__name__).exception(
                    "Transcription failed for extracted audio"
                )
        if transcripts_dir is not None and transcript.strip():
            _persist_transcript(
                transcript,
                transcripts_dir=transcripts_dir,
                stem=stem,
                source_url=url,
                source_language=source_language,
                provider=transcription_provider,
                video_path=persisted_video,
            )
        if consumer is not None:
            consumer(audio, frames)
        return MediaResult(
            True,
            audio.exists(),
            len(frames),
            frame_text,
            transcript,
            source_language,
        )
    except subprocess.TimeoutExpired as error:
        raise RuntimeError("media extraction timed out") from error
    except (OSError, subprocess.CalledProcessError) as error:
        raise RuntimeError("media extraction failed") from error
    finally:
        shutil.rmtree(job_dir, ignore_errors=True)
