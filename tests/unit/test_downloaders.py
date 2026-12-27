from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from reelbrain.worker.downloaders import (
    DownloadError,
    build_gallerydl_command,
    build_worker_gallerydl_command,
    download_with_gallerydl,
    download_with_instaloader,
    download_with_ytdlp,
    find_video_file,
    load_netscape_cookies,
    normalize_profile_username,
    run_gallerydl_command,
    shortcode_from_url,
    validate_sleep_request,
)
from reelbrain.worker.extract import MediaResult, extract_media

INSTAGRAM_URL = "https://www.instagram.com/reel/ABC/"
VIDEO_URL = "https://cdn.invalid/video.mp4"
SECRET = "secret-cookie-value"


def _write_cookie_file(path: Path, rows: list[tuple[str, str, str]]) -> Path:
    lines = ["# Netscape HTTP Cookie File"]
    for domain, name, value in rows:
        domain_specified = "TRUE" if domain.startswith(".") else "FALSE"
        lines.append(
            f"{domain}\t{domain_specified}\t/\tTRUE\t2147483647\t{name}\t{value}"
        )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def _instagram_cookies(tmp_path: Path) -> Path:
    return _write_cookie_file(
        tmp_path / "cookies.txt",
        [
            (".instagram.com", "sessionid", "secret-session"),
            ("i.instagram.com", "csrftoken", "csrf-token"),
            (".example.com", "other", "should-be-ignored"),
        ],
    )


def _completed(args: list[str], returncode: int = 0, stderr: str = ""):
    return subprocess.CompletedProcess(
        args=args, returncode=returncode, stdout="", stderr=stderr
    )


def _write_ffmpeg_outputs(args: list[str]) -> None:
    if args[-1].endswith("audio.wav"):
        Path(args[-1]).write_bytes(b"wav")
    elif args[-1].endswith("%03d.jpg"):
        output = Path(args[-1])
        output.parent.mkdir(parents=True, exist_ok=True)
        (output.parent / "001.jpg").write_bytes(b"frame")


def _fallback_must_not_run(*args, **kwargs):
    raise AssertionError("instaloader fallback must not run")


def test_load_netscape_cookies_filters_to_instagram_domains(tmp_path: Path) -> None:
    cookies = load_netscape_cookies(_instagram_cookies(tmp_path))

    assert cookies == {"sessionid": "secret-session", "csrftoken": "csrf-token"}


def test_load_netscape_cookies_errors_do_not_echo_contents(tmp_path: Path) -> None:
    with pytest.raises(DownloadError) as missing:
        load_netscape_cookies(tmp_path / "missing-cookies.txt")
    assert missing.value.reason == "cookies_missing"
    assert not str(missing.value).endswith("missing-cookies.txt")

    invalid = tmp_path / "invalid.txt"
    invalid.write_text(f"not a netscape cookies file {SECRET}\n", encoding="utf-8")
    with pytest.raises(DownloadError) as broken:
        load_netscape_cookies(invalid)
    assert broken.value.reason == "cookies_invalid"
    assert SECRET not in str(broken.value)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("5.0-8.0", "5.0-8.0"), (" 6 ", "6"), ("5-8", "5-8"), ("0.5-1.25", "0.5-1.25")],
)
def test_validate_sleep_request_accepts_seconds_and_ranges(raw, expected) -> None:
    assert validate_sleep_request(raw) == expected


@pytest.mark.parametrize(
    "raw", ["", "0", "0-5", "-1", "8-5", "5-8-9", "fast", "1,2", "5.0-", "  "]
)
def test_validate_sleep_request_rejects_bad_values(raw: str) -> None:
    with pytest.raises(ValueError):
        validate_sleep_request(raw)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("@Example.User_1", "Example.User_1"), ("creator_2026", "creator_2026")],
)
def test_normalize_profile_username_normalizes_handles(raw, expected) -> None:
    assert normalize_profile_username(raw) == expected


@pytest.mark.parametrize(
    "raw", ["", "@", "bad/name", "has space", "a" * 31, "emoji😀", "user?tab=reels"]
)
def test_normalize_profile_username_rejects_invalid_handles(raw: str) -> None:
    with pytest.raises(ValueError):
        normalize_profile_username(raw)


def test_shortcode_from_url_handles_reels_posts_and_ignores_profiles() -> None:
    assert shortcode_from_url("https://www.instagram.com/reel/ABC_1-2/") == "ABC_1-2"
    assert shortcode_from_url("https://instagram.com/p/POST9/?igsh=x") == "POST9"
    assert shortcode_from_url("https://www.instagram.com/creator/") is None
    assert shortcode_from_url("https://www.facebook.com/reel/636216875539019/") is None
    assert shortcode_from_url("https://fb.watch/shareCode/") is None


def test_build_gallerydl_command_modes_and_cookie_precedence(tmp_path: Path) -> None:
    destination = tmp_path / "downloads"
    archive = tmp_path / "archive.txt"
    cookies = tmp_path / "cookies.txt"
    input_file = tmp_path / "urls.txt"
    input_file.write_text("https://www.instagram.com/reel/ONE/\n", encoding="utf-8")

    single = build_gallerydl_command(
        destination=destination,
        archive_file=archive,
        sleep_request_s="5.0-8.0",
        url=INSTAGRAM_URL,
        cookies_file=cookies,
        cookies_from_browser="chrome",
    )
    assert single == [
        "gallery-dl",
        "--cookies",
        str(cookies),
        "-d",
        str(destination),
        "--download-archive",
        str(archive),
        "--sleep-request",
        "5.0-8.0",
        INSTAGRAM_URL,
    ]

    batch = build_gallerydl_command(
        destination=destination,
        archive_file=archive,
        sleep_request_s="6",
        input_file=input_file,
        cookies_from_browser="firefox",
    )
    assert batch == [
        "gallery-dl",
        "--cookies-from-browser",
        "firefox",
        "-d",
        str(destination),
        "--download-archive",
        str(archive),
        "--sleep-request",
        "6",
        "--input-file",
        str(input_file),
    ]

    profile = build_gallerydl_command(
        destination=destination,
        archive_file=archive,
        sleep_request_s="5.0-8.0",
        profile="@Example.User",
    )
    assert profile == [
        "gallery-dl",
        "-d",
        str(destination),
        "--download-archive",
        str(archive),
        "--sleep-request",
        "5.0-8.0",
        "-o",
        "include=posts,reels,highlights",
        "https://www.instagram.com/Example.User/",
    ]


def test_build_gallerydl_command_requires_exactly_one_mode(tmp_path: Path) -> None:
    kwargs = {
        "destination": tmp_path / "downloads",
        "archive_file": tmp_path / "archive.txt",
    }
    with pytest.raises(ValueError, match="exactly one"):
        build_gallerydl_command(**kwargs)
    with pytest.raises(ValueError, match="exactly one"):
        build_gallerydl_command(
            **kwargs, url=INSTAGRAM_URL, profile="@creator", input_file=tmp_path
        )
    with pytest.raises(ValueError, match="sleep request range"):
        build_gallerydl_command(**kwargs, url=INSTAGRAM_URL, sleep_request_s="8-5")


def test_build_worker_gallerydl_command_omits_archive_and_prefers_cookies_file(
    tmp_path: Path,
) -> None:
    cookies = tmp_path / "cookies.txt"
    destination = tmp_path / "job"
    preferred = build_worker_gallerydl_command(
        INSTAGRAM_URL,
        destination=destination,
        cookies_file=cookies,
        cookies_from_browser="chrome",
        sleep_request_s="5.0-7.0",
    )
    assert preferred == [
        "gallery-dl",
        "--cookies",
        str(cookies),
        "-d",
        str(destination),
        "--sleep-request",
        "5.0-7.0",
        INSTAGRAM_URL,
    ]

    browser_only = build_worker_gallerydl_command(
        INSTAGRAM_URL,
        destination=destination,
        cookies_from_browser="chrome",
        sleep_request_s="5.0-7.0",
    )
    assert browser_only == [
        "gallery-dl",
        "--cookies-from-browser",
        "chrome",
        "-d",
        str(destination),
        "--sleep-request",
        "5.0-7.0",
        INSTAGRAM_URL,
    ]


def test_find_video_file_recurses_and_ignores_partial_or_empty(tmp_path: Path) -> None:
    root = tmp_path / "job"
    post = root / "instagram" / "owner" / "post"
    post.mkdir(parents=True)
    (post / "photo.jpg").write_bytes(b"image")
    (post / "empty.mp4").write_bytes(b"")
    (post / "video.mp4.part").write_bytes(b"partial")
    expected = root / "instagram" / "owner" / "other" / "Reel.MP4"
    expected.parent.mkdir(parents=True)
    expected.write_bytes(b"video")

    assert find_video_file(root) == expected

    expected.unlink()
    assert find_video_file(root) is None


def test_run_gallerydl_command_returns_completion_and_maps_failures() -> None:
    calls = []

    def ok_runner(**kwargs):
        calls.append(kwargs)
        return _completed(kwargs["args"])

    completed = run_gallerydl_command(
        ["gallery-dl", INSTAGRAM_URL], runner=ok_runner, timeout_s=12
    )
    assert completed.returncode == 0
    assert calls == [
        {"args": ["gallery-dl", INSTAGRAM_URL], "check": False, "timeout": 12}
    ]

    def failing(**kwargs):
        return _completed(kwargs["args"], returncode=3, stderr=SECRET)

    with pytest.raises(DownloadError) as failed:
        run_gallerydl_command(["gallery-dl"], runner=failing)
    assert failed.value.reason == "failed"
    assert "code 3" in str(failed.value)
    assert SECRET not in str(failed.value)

    def timing_out(**kwargs):
        raise subprocess.TimeoutExpired(cmd="gallery-dl", timeout=5)

    with pytest.raises(DownloadError) as timeout:
        run_gallerydl_command(["gallery-dl"], runner=timing_out)
    assert timeout.value.reason == "timeout"

    def missing(**kwargs):
        raise FileNotFoundError("gallery-dl")

    with pytest.raises(DownloadError) as unavailable:
        run_gallerydl_command(["gallery-dl"], runner=missing)
    assert unavailable.value.reason == "unavailable"
    assert "not installed" in str(unavailable.value)

    def denied(**kwargs):
        raise OSError("denied")

    with pytest.raises(DownloadError) as os_error:
        run_gallerydl_command(["gallery-dl"], runner=denied)
    assert os_error.value.reason == "unavailable"


def test_download_with_ytdlp_uses_cookies_and_returns_video(tmp_path: Path) -> None:
    calls = []

    def runner(**kwargs):
        calls.append(kwargs)
        output = Path(kwargs["args"][kwargs["args"].index("-o") + 1])
        output.parent.mkdir(parents=True, exist_ok=True)
        (output.parent / "video.mp4").write_bytes(b"video")
        return _completed(kwargs["args"])

    job_dir = tmp_path / "job"
    result = download_with_ytdlp(
        INSTAGRAM_URL,
        job_dir,
        timeout_s=25,
        runner=runner,
        cookies_from_browser="chrome",
        cookies_file="cookies.txt",
    )

    assert result == job_dir / "video.mp4"
    args = calls[0]["args"]
    assert args[:3] == ["yt-dlp", "-f", "worst[ext=mp4]/worst"]
    assert args[args.index("-o") + 1] == str(job_dir / "video.%(ext)s")
    assert args[args.index("--cookies-from-browser") + 1] == "chrome"
    assert args[args.index("--cookies") + 1] == "cookies.txt"
    assert args[-1] == INSTAGRAM_URL
    assert calls[0]["timeout"] == 25
    assert calls[0]["check"] is True


def test_download_with_ytdlp_maps_failures(tmp_path: Path) -> None:
    def returning(returncode: int, stderr: str):
        return lambda **kwargs: _completed(
            kwargs["args"], returncode=returncode, stderr=stderr
        )

    def raising(error: Exception):
        def runner(**kwargs):
            raise error

        return runner

    cases = [
        (
            "blocked",
            returning(1, "Sign in to confirm you are not a bot"),
            "blocked",
        ),
        ("not_found", returning(1, "ERROR: HTTP Error 404: Not Found"), "not_found"),
        (
            "private",
            raising(
                subprocess.CalledProcessError(1, ["yt-dlp"], stderr="Private video")
            ),
            "private",
        ),
        (
            "timeout",
            raising(subprocess.TimeoutExpired(cmd="yt-dlp", timeout=10)),
            "timeout",
        ),
        ("unavailable", raising(FileNotFoundError("yt-dlp")), "unavailable"),
    ]
    for label, runner, reason in cases:
        with pytest.raises(DownloadError) as error:
            download_with_ytdlp(
                INSTAGRAM_URL, tmp_path / label, timeout_s=10, runner=runner
            )
        assert error.value.reason == reason


def test_download_with_gallerydl_finds_nested_video_and_passes_settings(
    tmp_path: Path,
) -> None:
    calls = []

    def runner(**kwargs):
        args = kwargs["args"]
        calls.append(kwargs)
        destination = Path(args[args.index("-d") + 1])
        nested = destination / "instagram" / "owner" / "reel.mp4"
        nested.parent.mkdir(parents=True, exist_ok=True)
        nested.write_bytes(b"gallery-video")
        return _completed(args)

    job_dir = tmp_path / "job"
    result = download_with_gallerydl(
        INSTAGRAM_URL,
        job_dir,
        timeout_s=45,
        runner=runner,
        cookies_file="cookies.txt",
        cookies_from_browser="chrome",
        sleep_request_s="5.0-8.0",
    )

    assert result == job_dir / "instagram" / "owner" / "reel.mp4"
    args = calls[0]["args"]
    assert args[0] == "gallery-dl"
    assert args[args.index("-d") + 1] == str(job_dir)
    assert args[args.index("--cookies") + 1] == "cookies.txt"
    assert "--cookies-from-browser" not in args
    assert args[args.index("--sleep-request") + 1] == "5.0-8.0"
    assert "--download-archive" not in args
    assert args[-1] == INSTAGRAM_URL
    assert calls[0]["timeout"] == 45


def test_download_with_gallerydl_image_post_and_failures(tmp_path: Path) -> None:
    def image_only_runner(**kwargs):
        return _completed(kwargs["args"])

    assert (
        download_with_gallerydl(
            "https://www.instagram.com/p/IMAGE/",
            tmp_path / "image",
            timeout_s=10,
            runner=image_only_runner,
        )
        is None
    )

    def failing_runner(**kwargs):
        return _completed(kwargs["args"], returncode=1)

    with pytest.raises(DownloadError) as failed:
        download_with_gallerydl(
            INSTAGRAM_URL, tmp_path / "failed", timeout_s=10, runner=failing_runner
        )
    assert failed.value.reason == "failed"

    calls = []

    def must_not_run(**kwargs):
        calls.append(kwargs)
        return _completed(kwargs["args"])

    with pytest.raises(DownloadError) as invalid:
        download_with_gallerydl(
            INSTAGRAM_URL,
            tmp_path / "invalid",
            timeout_s=10,
            runner=must_not_run,
            sleep_request_s="8-5",
        )
    assert invalid.value.reason == "invalid_config"
    assert calls == []


def _named_error(
    name: str, message: str = "failure detail secret-cookie-value", **attrs
):
    error_type = type(name, (Exception,), {})
    error = error_type(message)
    for key, value in attrs.items():
        setattr(error, key, value)
    return error


def _install_fake_instaloader(
    monkeypatch,
    *,
    video_url: str | None = VIDEO_URL,
    post_error: Exception | None = None,
    get_error: Exception | None = None,
    chunks: tuple[bytes, ...] = (b"video-", b"bytes"),
    chunk_error: Exception | None = None,
):
    records = {"loaders": [], "post_calls": [], "responses": []}

    class FakeCookies:
        def __init__(self) -> None:
            self.updated: dict[str, str] = {}

        def update(self, values) -> None:
            self.updated.update(values)

    class FakeResponse:
        def __init__(self) -> None:
            self.closed = False

        def raise_for_status(self) -> None:
            return None

        def iter_content(self, chunk_size: int):
            assert chunk_size > 0
            yield from chunks
            if chunk_error is not None:
                raise chunk_error

        def close(self) -> None:
            self.closed = True

    class FakeSession:
        def __init__(self) -> None:
            self.cookies = FakeCookies()
            self.headers: dict[str, str] = {}
            self.get_calls = []

        def get(self, url: str, *, stream: bool, timeout: float):
            self.get_calls.append((url, stream, timeout))
            if get_error is not None:
                raise get_error
            response = FakeResponse()
            records["responses"].append(response)
            return response

    class FakeContext:
        def __init__(self) -> None:
            self._session = FakeSession()

        def update_cookies(self, cookie) -> None:
            self._session.cookies.update(cookie)

    class FakeLoader:
        def __init__(self, **kwargs) -> None:
            self.kwargs = kwargs
            self.context = FakeContext()
            records["loaders"].append(self)

    class FakePost:
        @classmethod
        def from_shortcode(cls, context, shortcode):
            records["post_calls"].append((context, shortcode))
            if post_error is not None:
                raise post_error
            return SimpleNamespace(video_url=video_url)

    module = SimpleNamespace(Instaloader=FakeLoader, Post=FakePost)
    monkeypatch.setitem(sys.modules, "instaloader", module)
    return records


def test_download_with_instaloader_streams_video_with_cookies(
    monkeypatch, tmp_path: Path
) -> None:
    cookies = _instagram_cookies(tmp_path)
    records = _install_fake_instaloader(monkeypatch)
    destination = tmp_path / "dest"

    target = download_with_instaloader(
        INSTAGRAM_URL, dest_dir=destination, cookies_file=cookies, timeout_s=30
    )

    assert target == destination / "ABC.mp4"
    assert target.read_bytes() == b"video-bytes"
    loader = records["loaders"][0]
    assert loader.kwargs["sleep"] is True
    assert loader.kwargs["quiet"] is True
    assert loader.kwargs["download_pictures"] is False
    assert loader.kwargs["download_videos"] is False
    assert loader.kwargs["download_video_thumbnails"] is False
    assert loader.kwargs["download_geotags"] is False
    assert loader.kwargs["download_comments"] is False
    assert loader.kwargs["save_metadata"] is False
    assert loader.kwargs["compress_json"] is False
    assert loader.kwargs["max_connection_attempts"] == 2
    assert loader.kwargs["request_timeout"] == 30.0
    assert records["post_calls"][0][1] == "ABC"
    session = loader.context._session
    assert session.cookies.updated == {
        "sessionid": "secret-session",
        "csrftoken": "csrf-token",
    }
    assert session.headers["X-CSRFToken"] == "csrf-token"
    assert session.get_calls == [(VIDEO_URL, True, 30.0)]
    assert records["responses"][0].closed is True


def test_download_with_instaloader_without_cookies_skips_csrf_header(
    monkeypatch, tmp_path: Path
) -> None:
    records = _install_fake_instaloader(monkeypatch)

    target = download_with_instaloader(INSTAGRAM_URL, dest_dir=tmp_path / "dest")

    assert target.read_bytes() == b"video-bytes"
    session = records["loaders"][0].context._session
    assert session.cookies.updated == {}
    assert "X-CSRFToken" not in session.headers


def test_download_with_instaloader_rejects_unsupported_url_and_missing_package(
    monkeypatch, tmp_path: Path
) -> None:
    with pytest.raises(DownloadError) as unsupported:
        download_with_instaloader(
            "https://www.instagram.com/explore/", dest_dir=tmp_path
        )
    assert unsupported.value.reason == "unsupported_url"

    monkeypatch.setitem(sys.modules, "instaloader", None)
    with pytest.raises(DownloadError) as missing:
        download_with_instaloader(INSTAGRAM_URL, dest_dir=tmp_path)
    assert missing.value.reason == "unavailable"
    assert "not installed" in str(missing.value)


def test_download_with_instaloader_handles_missing_video_and_bad_cookies(
    monkeypatch, tmp_path: Path
) -> None:
    records = _install_fake_instaloader(monkeypatch, video_url=None)
    destination = tmp_path / "no-video"
    with pytest.raises(DownloadError) as no_video:
        download_with_instaloader(INSTAGRAM_URL, dest_dir=destination)
    assert no_video.value.reason == "no_video"
    assert not (destination / "ABC.mp4").exists()
    assert records["loaders"][0].context._session.get_calls == []

    records = _install_fake_instaloader(monkeypatch)
    with pytest.raises(DownloadError) as bad_cookies:
        download_with_instaloader(
            INSTAGRAM_URL,
            dest_dir=tmp_path / "bad-cookies",
            cookies_file=tmp_path / "missing-cookies.txt",
        )
    assert bad_cookies.value.reason == "cookies_missing"
    assert records["post_calls"] == []


def test_download_with_instaloader_maps_post_errors_without_secrets(
    monkeypatch, tmp_path: Path
) -> None:
    cases = [
        (_named_error("TooManyRequestsException"), "rate_limited"),
        (_named_error("LoginRequiredException"), "blocked"),
        (_named_error("QueryReturnedForbiddenException"), "blocked"),
        (_named_error("QueryReturnedNotFoundException"), "not_found"),
        (_named_error("ConnectionException"), "connection"),
        (TimeoutError("timed out"), "timeout"),
        (RuntimeError(SECRET), "failed"),
    ]
    for index, (error, reason) in enumerate(cases):
        _install_fake_instaloader(monkeypatch, post_error=error)
        destination = tmp_path / f"post-error-{index}"
        with pytest.raises(DownloadError) as raised:
            download_with_instaloader(INSTAGRAM_URL, dest_dir=destination)
        assert raised.value.reason == reason
        assert SECRET not in str(raised.value)
        assert not (destination / "ABC.mp4").exists()


def test_download_with_instaloader_maps_http_fetch_errors_and_cleans_partial(
    monkeypatch, tmp_path: Path
) -> None:
    for status, reason in [(429, "rate_limited"), (403, "blocked"), (404, "not_found")]:
        error = _named_error("HTTPError", response=SimpleNamespace(status_code=status))
        _install_fake_instaloader(monkeypatch, get_error=error)
        destination = tmp_path / f"http-{status}"
        with pytest.raises(DownloadError) as raised:
            download_with_instaloader(INSTAGRAM_URL, dest_dir=destination)
        assert raised.value.reason == reason
        assert not (destination / "ABC.mp4").exists()

    _install_fake_instaloader(
        monkeypatch,
        chunks=(b"partial-",),
        chunk_error=_named_error("ConnectionException"),
    )
    destination = tmp_path / "partial"
    with pytest.raises(DownloadError) as interrupted:
        download_with_instaloader(INSTAGRAM_URL, dest_dir=destination)
    assert interrupted.value.reason == "connection"
    assert not (destination / "ABC.mp4").exists()


def test_extract_media_uses_gallerydl_backend_without_fallback(tmp_path: Path) -> None:
    calls = []
    video_paths = []

    def runner(**kwargs):
        args = kwargs["args"]
        calls.append(args)
        if args[0] == "gallery-dl":
            destination = Path(args[args.index("-d") + 1])
            nested = destination / "instagram" / "owner" / "reel.mp4"
            nested.parent.mkdir(parents=True, exist_ok=True)
            nested.write_bytes(b"gallery-video")
            video_paths.append(nested)
        elif args[0] == "ffmpeg":
            assert video_paths[0].exists()
            _write_ffmpeg_outputs(args)
        return _completed(args)

    result = extract_media(
        "https://www.instagram.com/reel/GAL/",
        job_id=21,
        temp_root=tmp_path,
        timeout_s=33,
        runner=runner,
        ocr_enabled=False,
        cookies_from_browser="chrome",
        cookies_file="cookies.txt",
        download_backend="gallery-dl",
        gallerydl_sleep_request_s="5.0-8.0",
        instaloader_downloader=_fallback_must_not_run,
    )

    assert result == MediaResult(True, True, 1)
    assert [call[0] for call in calls] == ["gallery-dl", "ffmpeg", "ffmpeg"]
    gallery_args = calls[0]
    assert gallery_args[gallery_args.index("-d") + 1] == str(tmp_path / "21")
    assert gallery_args[gallery_args.index("--cookies") + 1] == "cookies.txt"
    assert "--cookies-from-browser" not in gallery_args
    assert gallery_args[gallery_args.index("--sleep-request") + 1] == "5.0-8.0"
    assert "--download-archive" not in gallery_args
    assert gallery_args[-1] == "https://www.instagram.com/reel/GAL/"
    assert not (tmp_path / "21").exists()


def test_extract_media_gallerydl_image_post_skips_ffmpeg_without_fallback(
    tmp_path: Path,
) -> None:
    calls = []

    def runner(**kwargs):
        calls.append(kwargs["args"])
        return _completed(kwargs["args"])

    result = extract_media(
        "https://www.instagram.com/p/IMAGE/",
        job_id=22,
        temp_root=tmp_path,
        runner=runner,
        ocr_enabled=False,
        download_backend="gallery-dl",
        instaloader_downloader=_fallback_must_not_run,
    )

    assert result == MediaResult(False, False, 0)
    assert [call[0] for call in calls] == ["gallery-dl"]
    assert not (tmp_path / "22").exists()


def test_extract_media_falls_back_to_instaloader_after_ytdlp_failure(
    tmp_path: Path,
) -> None:
    calls = []
    fallback_calls = []

    def runner(**kwargs):
        args = kwargs["args"]
        calls.append(args)
        if args[0] == "yt-dlp":
            return _completed(args, returncode=1, stderr="Sign in to confirm")
        assert args[0] == "ffmpeg"
        _write_ffmpeg_outputs(args)
        return _completed(args)

    def fallback(url, **kwargs):
        fallback_calls.append((url, kwargs))
        destination = Path(kwargs["dest_dir"])
        assert destination.is_dir()
        video = destination / "ABC.mp4"
        video.write_bytes(b"fallback-video")
        return video

    url = "https://www.instagram.com/reel/ABC/"
    result = extract_media(
        url,
        job_id=23,
        temp_root=tmp_path,
        timeout_s=17,
        runner=runner,
        ocr_enabled=False,
        cookies_from_browser="chrome",
        cookies_file="cookies.txt",
        instaloader_downloader=fallback,
    )

    assert result == MediaResult(True, True, 1)
    assert [call[0] for call in calls] == ["yt-dlp", "ffmpeg", "ffmpeg"]
    assert fallback_calls == [
        (
            url,
            {
                "dest_dir": tmp_path / "23",
                "cookies_file": "cookies.txt",
                "timeout_s": 17,
            },
        )
    ]
    assert not (tmp_path / "23").exists()


def test_extract_media_gallerydl_failure_falls_back_to_instaloader(
    tmp_path: Path,
) -> None:
    calls = []
    fallback_calls = []

    def runner(**kwargs):
        args = kwargs["args"]
        calls.append(args)
        if args[0] == "gallery-dl":
            return _completed(args, returncode=1)
        _write_ffmpeg_outputs(args)
        return _completed(args)

    def fallback(url, **kwargs):
        fallback_calls.append((url, kwargs))
        video = Path(kwargs["dest_dir"]) / "ABC.mp4"
        video.write_bytes(b"fallback-video")
        return video

    result = extract_media(
        INSTAGRAM_URL,
        job_id=24,
        temp_root=tmp_path,
        runner=runner,
        ocr_enabled=False,
        download_backend="gallery-dl",
        instaloader_downloader=fallback,
    )

    assert result == MediaResult(True, True, 1)
    assert [call[0] for call in calls] == ["gallery-dl", "ffmpeg", "ffmpeg"]
    assert fallback_calls[0][1]["cookies_file"] is None
    assert fallback_calls[0][1]["timeout_s"] == 120
    assert not (tmp_path / "24").exists()


def test_extract_media_skips_fallback_when_disabled_and_cleans_temp(
    tmp_path: Path,
) -> None:
    calls = []

    def runner(**kwargs):
        calls.append(kwargs["args"])
        return _completed(kwargs["args"], returncode=1, stderr="Sign in")

    with pytest.raises(RuntimeError) as raised:
        extract_media(
            INSTAGRAM_URL,
            job_id=25,
            temp_root=tmp_path,
            runner=runner,
            ocr_enabled=False,
            instaloader_fallback=False,
            instaloader_downloader=_fallback_must_not_run,
        )

    assert raised.value.reason == "blocked"
    assert [call[0] for call in calls] == ["yt-dlp"]
    assert not (tmp_path / "25").exists()


def test_extract_media_reports_clean_failure_when_both_downloaders_fail(
    tmp_path: Path,
) -> None:
    def runner(**kwargs):
        return _completed(kwargs["args"], returncode=1, stderr="Sign in")

    def failing_fallback(url, **kwargs):
        raise RuntimeError(SECRET)

    with pytest.raises(RuntimeError) as raised:
        extract_media(
            INSTAGRAM_URL,
            job_id=26,
            temp_root=tmp_path,
            runner=runner,
            ocr_enabled=False,
            instaloader_downloader=failing_fallback,
        )

    assert raised.value.reason == "failed"
    assert SECRET not in str(raised.value)
    assert not (tmp_path / "26").exists()

    def empty_fallback(url, **kwargs):
        video = Path(kwargs["dest_dir"]) / "ABC.mp4"
        video.write_bytes(b"")
        return video

    with pytest.raises(RuntimeError) as empty:
        extract_media(
            INSTAGRAM_URL,
            job_id=27,
            temp_root=tmp_path,
            runner=runner,
            ocr_enabled=False,
            instaloader_downloader=empty_fallback,
        )
    assert empty.value.reason == "empty_media"
    assert not (tmp_path / "27").exists()


def test_extract_media_gallerydl_failure_surfaces_when_fallback_also_fails(
    tmp_path: Path,
) -> None:
    def runner(**kwargs):
        return _completed(kwargs["args"], returncode=1)

    def failing_fallback(url, **kwargs):
        raise DownloadError("rate_limited", "installer fallback blocked")

    with pytest.raises(RuntimeError) as raised:
        extract_media(
            INSTAGRAM_URL,
            job_id=28,
            temp_root=tmp_path,
            runner=runner,
            ocr_enabled=False,
            download_backend="gallery-dl",
            instaloader_downloader=failing_fallback,
        )

    assert raised.value.reason == "rate_limited"
    assert not (tmp_path / "28").exists()


def test_extract_media_rejects_invalid_backend(tmp_path: Path) -> None:
    with pytest.raises(RuntimeError) as raised:
        extract_media(
            INSTAGRAM_URL,
            job_id=29,
            temp_root=tmp_path,
            download_backend="curl",
            instaloader_fallback=False,
        )

    assert "unsupported download backend" in str(raised.value)
    assert not (tmp_path / "29").exists()


def test_extract_media_facebook_failure_skips_instaloader_fallback(
    tmp_path: Path,
) -> None:
    calls = []

    def runner(**kwargs):
        args = kwargs["args"]
        calls.append(args)
        return _completed(args, returncode=1, stderr="Sign in to confirm")

    facebook_url = "https://www.facebook.com/reel/636216875539019/"
    with pytest.raises(DownloadError) as raised:
        extract_media(
            facebook_url,
            job_id=30,
            temp_root=tmp_path,
            runner=runner,
            ocr_enabled=False,
            instaloader_downloader=_fallback_must_not_run,
        )

    assert raised.value.reason == "blocked"
    assert [call[0] for call in calls] == ["yt-dlp"]
    assert calls[0][-1] == facebook_url
    assert not (tmp_path / "30").exists()


def test_extract_media_handles_facebook_reel_video(tmp_path: Path) -> None:
    calls = []

    def runner(**kwargs):
        args = kwargs["args"]
        calls.append(args)
        if args[0] == "yt-dlp":
            output = Path(args[args.index("-o") + 1])
            output.parent.mkdir(parents=True, exist_ok=True)
            (output.parent / "video.mp4").write_bytes(b"facebook-video")
        elif args[0] == "ffmpeg":
            _write_ffmpeg_outputs(args)
        return _completed(args)

    facebook_url = "https://www.facebook.com/reel/636216875539019/"
    result = extract_media(
        facebook_url,
        job_id=31,
        temp_root=tmp_path,
        runner=runner,
        ocr_enabled=False,
        instaloader_downloader=_fallback_must_not_run,
    )

    assert result == MediaResult(True, True, 1)
    assert [call[0] for call in calls] == ["yt-dlp", "ffmpeg", "ffmpeg"]
    assert calls[0][-1] == facebook_url
    assert not (tmp_path / "31").exists()
