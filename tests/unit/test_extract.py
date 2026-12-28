from __future__ import annotations

import json
import subprocess
import sys
import types
from datetime import UTC, datetime

import pytest

import reelbrain.worker.extract as extract_module
from reelbrain.worker.extract import (
    ExtractError,
    Metadata,
    fetch_instagram_metadata,
    fetch_metadata,
)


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


def test_fetch_metadata_uses_instaloader_fallback_for_instagram_only(monkeypatch):
    calls: list[tuple[str, dict]] = []

    def fallback(url: str, **kwargs):
        calls.append((url, kwargs))
        return Metadata(
            caption="instagram caption",
            author="creator",
            upload_date="2026-12-27",
            duration_s=12.5,
        )

    def failing_runner(**_):
        return subprocess.CompletedProcess(
            args=["yt-dlp"], returncode=1, stdout="", stderr="login required"
        )

    monkeypatch.setattr(extract_module, "fetch_instagram_metadata", fallback)
    url = "https://www.instagram.com/reel/ABC/"
    result = fetch_metadata(
        url,
        timeout_s=30,
        cookies_file="cookies.txt",
        runner=failing_runner,
        instagram_fallback=True,
    )

    assert result == Metadata(
        caption="instagram caption",
        author="creator",
        upload_date="2026-12-27",
        duration_s=12.5,
    )
    assert calls == [(url, {"cookies_file": "cookies.txt", "timeout_s": 30})]

    with pytest.raises(ExtractError):
        fetch_metadata(url, runner=failing_runner)
    with pytest.raises(ExtractError):
        fetch_metadata(
            "https://www.facebook.com/reel/123/",
            runner=failing_runner,
            instagram_fallback=True,
        )
    assert len(calls) == 1


def test_fetch_instagram_metadata_parses_post(monkeypatch) -> None:
    records: dict[str, object] = {}

    class FakeSession:
        def __init__(self) -> None:
            self.cookies: dict[str, str] = {}
            self.headers: dict[str, str] = {}

    class FakeContext:
        def __init__(self) -> None:
            self._session = FakeSession()

        def update_cookies(self, values: dict[str, str]) -> None:
            self._session.cookies.update(values)

    class FakeLoader:
        def __init__(self, **kwargs) -> None:
            records["loader"] = kwargs
            self.context = FakeContext()

    class FakePost:
        @classmethod
        def from_shortcode(cls, context, shortcode):
            records["shortcode"] = shortcode
            return types.SimpleNamespace(
                caption="caption text",
                owner_username="creator.name",
                date_utc=datetime(2026, 12, 27, 12, 0, tzinfo=UTC),
                video_duration=14.25,
            )

    monkeypatch.setitem(
        sys.modules,
        "instaloader",
        types.SimpleNamespace(Instaloader=FakeLoader, Post=FakePost),
    )

    result = fetch_instagram_metadata(
        "https://www.instagram.com/reel/ABC/", timeout_s=45
    )

    assert result == Metadata(
        caption="caption text",
        author="creator.name",
        upload_date="2026-12-27",
        duration_s=14.25,
    )
    assert records["shortcode"] == "ABC"
    assert records["loader"]["request_timeout"] == 45


def test_fetch_instagram_metadata_maps_errors(monkeypatch) -> None:
    with pytest.raises(ExtractError) as unsupported:
        fetch_instagram_metadata("https://www.facebook.com/reel/123/")
    assert unsupported.value.reason == "unsupported_url"

    monkeypatch.setitem(sys.modules, "instaloader", None)
    with pytest.raises(ExtractError) as missing:
        fetch_instagram_metadata("https://www.instagram.com/reel/ABC/")
    assert missing.value.reason == "unavailable"

    class LoginRequiredException(Exception):
        pass

    class FakeLoader:
        def __init__(self, **kwargs) -> None:
            self.context = object()

    class FakePost:
        @classmethod
        def from_shortcode(cls, context, shortcode):
            raise LoginRequiredException("login needed")

    monkeypatch.setitem(
        sys.modules,
        "instaloader",
        types.SimpleNamespace(Instaloader=FakeLoader, Post=FakePost),
    )
    with pytest.raises(ExtractError) as blocked:
        fetch_instagram_metadata("https://www.instagram.com/reel/ABC/")
    assert blocked.value.reason == "blocked"
