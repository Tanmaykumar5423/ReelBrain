from __future__ import annotations

import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from reelbrain.worker.cleanup import clear_temp_root
from reelbrain.worker.extract import MediaResult, extract_media
from reelbrain.worker.pipeline import make_media_step


def test_media_extraction_converts_audio_and_frames_then_cleans_temp_dir(
    tmp_path: Path,
) -> None:
    observed: list[tuple[bytes, bytes]] = []

    def runner(**kwargs):
        args = kwargs["args"]
        if args[0] == "yt-dlp":
            output = Path(args[args.index("-o") + 1])
            output.parent.mkdir(parents=True, exist_ok=True)
            (output.parent / "video.mp4").write_bytes(b"video")
        elif args[0] == "ffmpeg" and args[-1].endswith("audio.wav"):
            output = Path(args[-1])
            output.write_bytes(b"wav")
        elif args[0] == "ffmpeg" and args[-1].endswith("%03d.jpg"):
            output = Path(args[-1])
            output.parent.mkdir(parents=True, exist_ok=True)
            (output.parent / "001.jpg").write_bytes(b"frame")
        return subprocess.CompletedProcess(
            args=args, returncode=0, stdout="", stderr=""
        )

    result = extract_media(
        "https://www.instagram.com/reel/ABC/",
        job_id=7,
        temp_root=tmp_path,
        interval_s=2,
        runner=runner,
        consumer=lambda audio, frames: observed.append(
            (audio.read_bytes(), frames[0].read_bytes())
        ),
    )

    assert result == MediaResult(has_video=True, audio_created=True, frame_count=1)
    assert len(observed) == 1
    assert observed == [(b"wav", b"frame")]
    assert not (tmp_path / "7").exists()


def test_media_extraction_runs_configured_ocr_before_cleanup(tmp_path: Path) -> None:
    observed: list[tuple[list[Path], int, float]] = []

    def runner(**kwargs):
        args = kwargs["args"]
        if args[0] == "yt-dlp":
            output = Path(args[args.index("-o") + 1])
            output.parent.mkdir(parents=True, exist_ok=True)
            (output.parent / "video.mp4").write_bytes(b"video")
        elif args[0] == "ffmpeg" and args[-1].endswith("audio.wav"):
            Path(args[-1]).write_bytes(b"wav")
        elif args[0] == "ffmpeg" and args[-1].endswith("%03d.jpg"):
            output = Path(args[-1])
            output.parent.mkdir(parents=True, exist_ok=True)
            (output.parent / "001.jpg").write_bytes(b"frame")
        return subprocess.CompletedProcess(
            args=args, returncode=0, stdout="", stderr=""
        )

    def fake_ocr(frames, *, max_frames, confidence_threshold, logger):
        del logger
        frame_list = list(frames)
        observed.append((frame_list, max_frames, confidence_threshold))
        assert frame_list[0].exists()
        return "Deadline: November 12"

    result = extract_media(
        "https://www.instagram.com/reel/OCR/",
        job_id=10,
        temp_root=tmp_path,
        runner=runner,
        ocr_extractor=fake_ocr,
        max_frames_for_ocr=4,
        confidence_threshold=0.72,
    )

    assert result.frame_text == "Deadline: November 12"
    assert observed[0][1:] == (4, 0.72)
    assert not observed[0][0][0].exists()


def test_media_extraction_transcribes_audio_before_cleanup(tmp_path: Path) -> None:
    def runner(**kwargs):
        args = kwargs["args"]
        if args[0] == "yt-dlp":
            output = Path(args[args.index("-o") + 1])
            output.parent.mkdir(parents=True, exist_ok=True)
            (output.parent / "video.mp4").write_bytes(b"video")
        elif args[0] == "ffmpeg" and args[-1].endswith("audio.wav"):
            Path(args[-1]).write_bytes(b"wav")
        elif args[0] == "ffmpeg" and args[-1].endswith("%03d.jpg"):
            output = Path(args[-1])
            output.parent.mkdir(parents=True, exist_ok=True)
            (output.parent / "001.jpg").write_bytes(b"frame")
        return subprocess.CompletedProcess(
            args=args, returncode=0, stdout="", stderr=""
        )

    observed = []

    def transcriber(path):
        observed.append(path.exists())
        return SimpleNamespace(text="Hello world", language="en")

    result = extract_media(
        "https://www.instagram.com/reel/ABC/",
        job_id=11,
        temp_root=tmp_path,
        runner=runner,
        transcriber=transcriber,
    )
    assert result.transcript == "Hello world"
    assert result.source_language == "en"
    assert observed == [True]
    assert not (tmp_path / "11").exists()


def test_media_extraction_persists_video_and_transcript_artifacts(
    tmp_path: Path,
) -> None:
    def runner(**kwargs):
        args = kwargs["args"]
        if args[0] == "yt-dlp":
            output = Path(args[args.index("-o") + 1])
            output.parent.mkdir(parents=True, exist_ok=True)
            (output.parent / "video.mp4").write_bytes(b"video")
        elif args[0] == "ffmpeg" and args[-1].endswith("audio.wav"):
            Path(args[-1]).write_bytes(b"wav")
        elif args[0] == "ffmpeg" and args[-1].endswith("%03d.jpg"):
            output = Path(args[-1])
            output.parent.mkdir(parents=True, exist_ok=True)
            (output.parent / "001.jpg").write_bytes(b"frame")
        return subprocess.CompletedProcess(
            args=args, returncode=0, stdout="", stderr=""
        )

    downloads = tmp_path / "data" / "downloads"
    transcripts = tmp_path / "data" / "transcripts"
    result = extract_media(
        "https://www.facebook.com/reel/123/",
        job_id=16,
        temp_root=tmp_path / "tmp",
        runner=runner,
        transcriber=lambda _path: SimpleNamespace(
            text="Hello world", language="en", provider="groq"
        ),
        downloads_dir=downloads,
        transcripts_dir=transcripts,
        artifact_name="fb_123",
        ocr_enabled=False,
    )

    assert result.has_video is True
    assert (downloads / "fb_123.mp4").read_bytes() == b"video"
    assert (transcripts / "fb_123.txt").read_text(encoding="utf-8") == "Hello world\n"
    metadata = json.loads((transcripts / "fb_123.json").read_text(encoding="utf-8"))
    assert metadata["shortcode"] == "fb_123"
    assert metadata["source_url"] == "https://www.facebook.com/reel/123/"
    assert metadata["video_file"] == str(downloads / "fb_123.mp4")
    assert metadata["transcript_file"] == str(transcripts / "fb_123.txt")
    assert metadata["language"] == "en"
    assert metadata["provider"] == "groq"
    assert metadata["characters"] == 11
    assert metadata["words"] == 2
    assert not (tmp_path / "tmp" / "16").exists()


def test_media_extraction_sanitizes_artifact_name(tmp_path: Path) -> None:
    def runner(**kwargs):
        args = kwargs["args"]
        if args[0] == "yt-dlp":
            output = Path(args[args.index("-o") + 1])
            output.parent.mkdir(parents=True, exist_ok=True)
            (output.parent / "video.mp4").write_bytes(b"video")
        elif args[0] == "ffmpeg" and args[-1].endswith("audio.wav"):
            Path(args[-1]).write_bytes(b"wav")
        elif args[0] == "ffmpeg" and args[-1].endswith("%03d.jpg"):
            output = Path(args[-1])
            output.parent.mkdir(parents=True, exist_ok=True)
            (output.parent / "001.jpg").write_bytes(b"frame")
        return subprocess.CompletedProcess(
            args=args, returncode=0, stdout="", stderr=""
        )

    downloads = tmp_path / "downloads"
    transcripts = tmp_path / "transcripts"
    extract_media(
        "https://www.instagram.com/reel/SAFE/",
        job_id=17,
        temp_root=tmp_path / "tmp",
        runner=runner,
        transcriber=lambda _path: SimpleNamespace(text="safe", language="en"),
        downloads_dir=downloads,
        transcripts_dir=transcripts,
        artifact_name="../evil name",
        ocr_enabled=False,
    )

    assert (downloads / "evil_name.mp4").is_file()
    assert (transcripts / "evil_name.txt").is_file()
    assert (transcripts / "evil_name.json").is_file()
    assert not (tmp_path / "evil_name.mp4").exists()


def test_media_extraction_cleans_temp_dir_after_failure(tmp_path: Path) -> None:
    def runner(**kwargs):
        raise subprocess.CalledProcessError(1, kwargs["args"], stderr="failed")

    with pytest.raises(RuntimeError):
        extract_media(
            "https://www.instagram.com/reel/ABC/",
            job_id=8,
            temp_root=tmp_path,
            runner=runner,
            instaloader_fallback=False,
        )

    assert not (tmp_path / "8").exists()


def test_media_extraction_passes_cookie_sources_only_to_ytdlp(tmp_path: Path) -> None:
    calls = []

    def runner(**kwargs):
        args = kwargs["args"]
        calls.append(args)
        if args[0] == "yt-dlp":
            output = Path(args[args.index("-o") + 1])
            output.parent.mkdir(parents=True, exist_ok=True)
            (output.parent / "video.mp4").write_bytes(b"video")
        elif args[0] == "ffmpeg" and args[-1].endswith("audio.wav"):
            Path(args[-1]).write_bytes(b"wav")
        elif args[0] == "ffmpeg" and args[-1].endswith("%03d.jpg"):
            output = Path(args[-1])
            output.parent.mkdir(parents=True, exist_ok=True)
        return subprocess.CompletedProcess(
            args=args, returncode=0, stdout="", stderr=""
        )

    extract_media(
        "https://www.instagram.com/reel/ABC/",
        job_id=15,
        temp_root=tmp_path,
        runner=runner,
        ocr_enabled=False,
        cookies_from_browser="chrome",
        cookies_file="cookies.txt",
    )
    ytdlp_args = calls[0]
    assert ytdlp_args[ytdlp_args.index("--cookies-from-browser") + 1] == "chrome"
    assert ytdlp_args[ytdlp_args.index("--cookies") + 1] == "cookies.txt"
    assert all(args[0] == "yt-dlp" or "--cookies" not in args for args in calls)


def test_media_extraction_uses_local_video_without_yt_dlp_and_preserves_source(
    tmp_path: Path,
) -> None:
    video = tmp_path / "downloaded.mp4"
    video.write_bytes(b"local video")
    commands = []

    def runner(**kwargs):
        args = kwargs["args"]
        commands.append(args)
        if args[0] == "ffmpeg" and args[-1].endswith("audio.wav"):
            Path(args[-1]).write_bytes(b"wav")
        elif args[0] == "ffmpeg" and args[-1].endswith("%03d.jpg"):
            output = Path(args[-1])
            output.parent.mkdir(parents=True, exist_ok=True)
            (output.parent / "001.jpg").write_bytes(b"frame")
        return subprocess.CompletedProcess(
            args=args, returncode=0, stdout="", stderr=""
        )

    result = extract_media(
        "https://www.instagram.com/reel/LOCAL/",
        job_id="local",
        temp_root=tmp_path / "temp",
        runner=runner,
        local_video=video,
        ocr_enabled=False,
    )
    assert result.has_video
    assert all(command[0] == "ffmpeg" for command in commands)
    assert video.read_bytes() == b"local video"
    assert not (tmp_path / "temp" / "local").exists()


def test_media_step_passes_ocr_config_to_extractor(monkeypatch, tmp_path: Path) -> None:
    observed = {}

    def fake_extract_media(url, **kwargs):
        observed.update(url=url, **kwargs)
        return MediaResult(True, False, 0)

    monkeypatch.setattr("reelbrain.worker.pipeline.extract_media", fake_extract_media)
    settings = SimpleNamespace(
        app=SimpleNamespace(data_dir=tmp_path / "data"),
        pipeline=SimpleNamespace(
            keyframe_interval_s=2,
            ytdlp_timeout_s=90,
            ocr_enabled=True,
            max_frames_for_ocr=6,
            ocr_confidence_threshold=0.75,
            cookies_from_browser="chrome",
            cookies_file="cookies.txt",
            download_backend="gallery-dl",
            instaloader_fallback=False,
            gallerydl_sleep_request_s="5.0-8.0",
        ),
    )
    process = make_media_step(settings, tmp_path)

    process(
        {
            "id": 12,
            "shortcode": "CONFIG",
            "url": "https://www.instagram.com/reel/CONFIG/",
        }
    )

    assert observed["url"] == "https://www.instagram.com/reel/CONFIG/"
    assert observed["job_id"] == 12
    assert observed["ocr_enabled"] is True
    assert observed["max_frames_for_ocr"] == 6
    assert observed["confidence_threshold"] == 0.75
    assert observed["cookies_from_browser"] == "chrome"
    assert observed["cookies_file"] == "cookies.txt"
    assert observed["download_backend"] == "gallery-dl"
    assert observed["instaloader_fallback"] is False
    assert observed["gallerydl_sleep_request_s"] == "5.0-8.0"
    assert observed["downloads_dir"] == tmp_path / "data" / "downloads"
    assert observed["transcripts_dir"] == tmp_path / "data" / "transcripts"
    assert observed["artifact_name"] == "CONFIG"


def test_media_step_defaults_new_download_settings_for_minimal_config(
    monkeypatch, tmp_path: Path
) -> None:
    observed = {}

    def fake_extract_media(url, **kwargs):
        observed.update(url=url, **kwargs)
        return MediaResult(True, False, 0)

    monkeypatch.setattr("reelbrain.worker.pipeline.extract_media", fake_extract_media)
    settings = SimpleNamespace(
        app=SimpleNamespace(data_dir=tmp_path / "data"),
        pipeline=SimpleNamespace(
            keyframe_interval_s=2,
            ytdlp_timeout_s=90,
            ocr_enabled=False,
            max_frames_for_ocr=0,
            ocr_confidence_threshold=0.6,
            cookies_from_browser=None,
            cookies_file=None,
        ),
    )

    make_media_step(settings, tmp_path)(
        {"id": 13, "url": "https://www.instagram.com/reel/MINIMAL/"}
    )

    assert observed["download_backend"] == "yt-dlp"
    assert observed["instaloader_fallback"] is True
    assert observed["gallerydl_sleep_request_s"] == "5.0-8.0"
    assert observed["instaloader_downloader"] is None
    assert observed["downloads_dir"] == tmp_path / "data" / "downloads"
    assert observed["transcripts_dir"] == tmp_path / "data" / "transcripts"
    assert observed["artifact_name"] == "13"


def test_image_only_post_skips_audio_and_frames(tmp_path: Path) -> None:
    calls: list[list[str]] = []

    def runner(**kwargs):
        calls.append(kwargs["args"])
        return subprocess.CompletedProcess(
            args=kwargs["args"], returncode=0, stdout="", stderr=""
        )

    result = extract_media(
        "https://www.instagram.com/p/IMAGE/",
        job_id=9,
        temp_root=tmp_path,
        runner=runner,
    )

    assert result == MediaResult(has_video=False, audio_created=False, frame_count=0)
    assert len(calls) == 1
    assert not (tmp_path / "9").exists()


def test_default_runner_forwards_check_keyword(monkeypatch) -> None:
    from reelbrain.worker import extract

    captured = {}

    def fake_run(**kwargs):
        captured.update(kwargs)
        return subprocess.CompletedProcess(args=kwargs["args"], returncode=0)

    monkeypatch.setattr(extract.subprocess, "run", fake_run)
    extract._default_runner(
        args=["ffmpeg", "-version"], capture_output=True, text=True, check=True
    )
    assert captured["check"] is True
    assert captured["args"] == ["ffmpeg", "-version"]


def test_clear_temp_root_removes_stale_job_artifacts(tmp_path: Path) -> None:
    stale = tmp_path / "tmp" / "old-job" / "frames"
    stale.mkdir(parents=True)
    (stale / "frame.jpg").write_bytes(b"frame")
    clear_temp_root(tmp_path / "tmp")
    assert list((tmp_path / "tmp").iterdir()) == []
