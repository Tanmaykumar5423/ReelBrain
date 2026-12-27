from __future__ import annotations

import json
import subprocess

import pytest

from reelbrain.worker.extract import ExtractError, Metadata, fetch_metadata


def _completed(payload: dict) -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess(
        args=["yt-dlp"], returncode=0, stdout=json.dumps(payload), stderr=""
    )


def test_fetch_metadata_parses_and_normalizes_ytdlp_output() -> None:
    calls: list[dict] = []

    def runner(**kwargs):
        calls.append(kwargs)
        return _completed(
            {
                "description": "caption",
                "uploader": "author",
                "upload_date": "20261024",
                "duration": 12.7,
            }
        )

    result = fetch_metadata(
        "https://www.instagram.com/reel/ABC/",
        timeout_s=20,
        cookies_file=r"C:\temp\cookies.txt",
        runner=runner,
    )

    assert result == Metadata(
        caption="caption",
        author="author",
        upload_date="2026-10-24",
        duration_s=12.7,
    )
    assert "--dump-json" in calls[0]["args"]
    assert "--no-download" in calls[0]["args"]
    assert calls[0]["args"][calls[0]["args"].index("--cookies") + 1] == (
        r"C:\temp\cookies.txt"
    )
    assert calls[0]["timeout"] == 20


def test_fetch_metadata_uses_channel_and_empty_defaults() -> None:
    result = fetch_metadata(
        "https://www.instagram.com/reel/ABC/",
        runner=lambda **_: _completed(
            {"channel": "channel-name", "upload_date": "invalid"}
        ),
    )

    assert result.author == "channel-name"
    assert result.caption is None
    assert result.upload_date is None
    assert result.duration_s is None


@pytest.mark.parametrize(
    ("stderr", "reason"),
    [
        ("Private video", "private"),
        ("HTTP Error 404: Not Found", "not_found"),
        ("Sign in to confirm you are not a bot", "blocked"),
        ("Unsupported URL: https://www.facebook.com/creator/reels", "unsupported_url"),
    ],
)
def test_fetch_metadata_classifies_ytdlp_failures(stderr: str, reason: str) -> None:
    def runner(**_):
        return subprocess.CompletedProcess(
            args=["yt-dlp"], returncode=1, stdout="", stderr=stderr
        )

    with pytest.raises(ExtractError) as raised:
        fetch_metadata("https://www.instagram.com/reel/ABC/", runner=runner)

    assert raised.value.reason == reason


def test_fetch_metadata_parses_facebook_reel_fields() -> None:
    calls: list[dict] = []

    def runner(**kwargs):
        calls.append(kwargs)
        return _completed(
            {
                "description": "facebook caption",
                "uploader": "Facebook Creator",
                "upload_date": "20250717",
                "duration": 60.84,
            }
        )

    url = "https://www.facebook.com/reel/636216875539019/"
    result = fetch_metadata(
        url,
        timeout_s=30,
        cookies_from_browser="chrome",
        cookies_file="cookies.txt",
        runner=runner,
    )

    assert result == Metadata(
        caption="facebook caption",
        author="Facebook Creator",
        upload_date="2025-07-17",
        duration_s=60.84,
    )
    args = calls[0]["args"]
    assert args[-1] == url
    assert args[args.index("--cookies") + 1] == "cookies.txt"
    assert args[args.index("--cookies-from-browser") + 1] == "chrome"


def test_fetch_metadata_classifies_timeout_and_bad_json() -> None:
    def timeout_runner(**_):
        raise subprocess.TimeoutExpired(cmd="yt-dlp", timeout=20)

    with pytest.raises(ExtractError) as timeout:
        fetch_metadata("https://www.instagram.com/reel/ABC/", runner=timeout_runner)
    assert timeout.value.reason == "timeout"

    with pytest.raises(ExtractError) as malformed:
        fetch_metadata(
            "https://www.instagram.com/reel/ABC/",
            runner=lambda **_: subprocess.CompletedProcess(
                args=["yt-dlp"], returncode=0, stdout="{", stderr=""
            ),
        )
    assert malformed.value.reason == "invalid_output"
