"""Download backends for reel media: yt-dlp, gallery-dl, and instaloader fallback."""

from __future__ import annotations

import logging
import re
import subprocess
from collections.abc import Callable, Sequence
from http.cookiejar import LoadError, MozillaCookieJar
from pathlib import Path
from typing import Any

Runner = Callable[..., subprocess.CompletedProcess[str]]

DEFAULT_SLEEP_REQUEST_S = "5.0-8.0"
VIDEO_SUFFIXES = frozenset({".mp4", ".m4v", ".mov", ".mkv", ".webm"})
_SHORTCODE_PATTERN = re.compile(
    r"(?:instagram\.com|instagr\.am)/(?:reel|reels|p|tv)/([A-Za-z0-9_-]+)"
)
_PROFILE_PATTERN = re.compile(r"^[A-Za-z0-9._]{1,30}$")
_SLEEP_PATTERN = re.compile(r"^\d+(?:\.\d+)?(?:-\d+(?:\.\d+)?)?$")

_LOGGER = logging.getLogger(__name__)


class DownloadError(RuntimeError):
    """A typed media-download failure."""

    def __init__(self, reason: str, message: str) -> None:
        super().__init__(message)
        self.reason = reason


def _default_runner(**kwargs: Any) -> subprocess.CompletedProcess[str]:
    return subprocess.run(**kwargs)


def failure_reason(stderr: str) -> str:
    """Classify downloader stderr into a small typed reason."""
    text = stderr.lower()
    if "unsupported url" in text:
        return "unsupported_url"
    if "private" in text:
        return "private"
    if "404" in text or "not found" in text or "does not exist" in text:
        return "not_found"
    if (
        "sign in" in text
        or "log in" in text
        or "login" in text
        or "bot" in text
        or "cookies" in text
    ):
        return "blocked"
    return "failed"


def shortcode_from_url(url: str) -> str | None:
    """Read a Reel/post shortcode from an Instagram URL without network access."""
    match = _SHORTCODE_PATTERN.search(url)
    return match.group(1) if match else None


def validate_sleep_request(value: str) -> str:
    """Validate gallery-dl --sleep-request seconds or a low-high range."""
    text = str(value).strip()
    if not _SLEEP_PATTERN.fullmatch(text):
        raise ValueError(
            "gallerydl_sleep_request_s must be seconds like '6' or a range "
            "like '5.0-8.0'"
        )
    lower_text, _, upper_text = text.partition("-")
    lower = float(lower_text)
    upper = float(upper_text) if upper_text else lower
    if lower <= 0 or upper < lower:
        raise ValueError("sleep request range must be positive and ordered low-high")
    return text


def normalize_profile_username(value: str) -> str:
    """Validate and normalize an Instagram profile handle."""
    username = str(value).strip().lstrip("@")
    if not _PROFILE_PATTERN.fullmatch(username):
        raise ValueError(
            "Instagram username may contain only letters, digits, dots, and "
            "underscores (1-30 characters)"
        )
    return username


def _is_instagram_domain(domain: str | None) -> bool:
    normalized = (domain or "").lower().lstrip(".")
    return normalized in {"instagram.com", "instagr.am"} or normalized.endswith(
        (".instagram.com", ".instagr.am")
    )


def load_netscape_cookies(cookies_file: str | Path) -> dict[str, str]:
    """Load Instagram cookies from a Netscape cookies.txt without logging values."""
    path = Path(cookies_file)
    if not path.is_file():
        raise DownloadError("cookies_missing", "cookies file not found")
    jar = MozillaCookieJar(str(path))
    try:
        jar.load(ignore_discard=True, ignore_expires=True)
    except (OSError, LoadError) as error:
        raise DownloadError(
            "cookies_invalid", "cookies file is not a readable Netscape cookies.txt"
        ) from error
    cookies: dict[str, str] = {}
    for cookie in jar:
        if _is_instagram_domain(cookie.domain) and cookie.name and cookie.value:
            cookies[cookie.name] = cookie.value
    return cookies


def build_worker_gallerydl_command(
    url: str,
    *,
    destination: Path | str,
    cookies_file: str | Path | None = None,
    cookies_from_browser: str | None = None,
    sleep_request_s: str = DEFAULT_SLEEP_REQUEST_S,
) -> list[str]:
    """Build the gallery-dl command for one Reel in the worker temp directory."""
    args = ["gallery-dl"]
    if cookies_file:
        args.extend(["--cookies", str(cookies_file)])
    elif cookies_from_browser:
        args.extend(["--cookies-from-browser", cookies_from_browser])
    args.extend(
        [
            "-d",
            str(destination),
            "--sleep-request",
            validate_sleep_request(sleep_request_s),
            url,
        ]
    )
    return args


def build_gallerydl_command(
    *,
    destination: Path | str,
    archive_file: Path | str,
    sleep_request_s: str = DEFAULT_SLEEP_REQUEST_S,
    url: str | None = None,
    input_file: Path | str | None = None,
    profile: str | None = None,
    cookies_file: str | Path | None = None,
    cookies_from_browser: str | None = None,
) -> list[str]:
    """Build the gallery-dl CLI command for a Reel, batch file, or profile."""
    if sum(value is not None for value in (url, input_file, profile)) != 1:
        raise ValueError("provide exactly one of url, input_file, or profile")
    args = ["gallery-dl"]
    if cookies_file:
        args.extend(["--cookies", str(cookies_file)])
    elif cookies_from_browser:
        args.extend(["--cookies-from-browser", cookies_from_browser])
    args.extend(
        [
            "-d",
            str(destination),
            "--download-archive",
            str(archive_file),
            "--sleep-request",
            validate_sleep_request(sleep_request_s),
        ]
    )
    if profile is not None:
        username = normalize_profile_username(profile)
        args.extend(
            [
                "-o",
                "include=posts,reels,highlights",
                f"https://www.instagram.com/{username}/",
            ]
        )
    elif input_file is not None:
        args.extend(["--input-file", str(input_file)])
    else:
        args.append(str(url))
    return args


def run_gallerydl_command(
    command: Sequence[str],
    *,
    runner: Runner | None = None,
    timeout_s: float | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run gallery-dl, mapping process failures to typed DownloadError."""
    execute = runner or _default_runner
    try:
        completed = execute(args=list(command), check=False, timeout=timeout_s)
    except subprocess.TimeoutExpired as error:
        raise DownloadError("timeout", "gallery-dl timed out") from error
    except FileNotFoundError as error:
        raise DownloadError(
            "unavailable",
            "gallery-dl is not installed; run: python -m pip install '.[download]'",
        ) from error
    except OSError as error:
        raise DownloadError("unavailable", "could not run gallery-dl") from error
    if completed.returncode != 0:
        raise DownloadError(
            "failed", f"gallery-dl exited with code {completed.returncode}"
        )
    return completed


def find_video_file(directory: Path | str) -> Path | None:
    """Find the first downloaded video under a directory tree."""
    root = Path(directory)
    candidates = [
        path
        for path in root.rglob("*")
        if path.is_file()
        and path.suffix.lower() in VIDEO_SUFFIXES
        and path.stat().st_size > 0
    ]
    return sorted(candidates)[0] if candidates else None


def download_with_ytdlp(
    url: str,
    job_dir: Path | str,
    *,
    timeout_s: float,
    runner: Runner | None = None,
    cookies_from_browser: str | None = None,
    cookies_file: str | None = None,
) -> Path | None:
    """Download the lowest compatible video with yt-dlp; None when no video exists."""
    args = [
        "yt-dlp",
        "-f",
        "worst[ext=mp4]/worst",
        "-o",
        str(Path(job_dir) / "video.%(ext)s"),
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
            check=True,
        )
    except subprocess.TimeoutExpired as error:
        raise DownloadError("timeout", "yt-dlp timed out") from error
    except subprocess.CalledProcessError as error:
        stderr = error.stderr if isinstance(error.stderr, str) else ""
        raise DownloadError(failure_reason(stderr), "yt-dlp failed") from error
    except OSError as error:
        raise DownloadError("unavailable", "could not run yt-dlp") from error
    returncode = getattr(completed, "returncode", 0)
    if returncode != 0:
        stderr = completed.stderr if isinstance(completed.stderr, str) else ""
        raise DownloadError(failure_reason(stderr), "yt-dlp failed")
    videos = list(Path(job_dir).glob("video.*"))
    return next((path for path in videos if path.suffix != ".part"), None)


def download_with_gallerydl(
    url: str,
    job_dir: Path | str,
    *,
    timeout_s: float,
    runner: Runner | None = None,
    cookies_from_browser: str | None = None,
    cookies_file: str | None = None,
    sleep_request_s: str = DEFAULT_SLEEP_REQUEST_S,
) -> Path | None:
    """Download one Reel with gallery-dl into job_dir; None when no video exists."""
    try:
        command = build_worker_gallerydl_command(
            url,
            destination=job_dir,
            cookies_file=cookies_file,
            cookies_from_browser=cookies_from_browser,
            sleep_request_s=sleep_request_s,
        )
    except ValueError as error:
        raise DownloadError("invalid_config", str(error)) from error
    run_gallerydl_command(command, runner=runner, timeout_s=timeout_s)
    return find_video_file(job_dir)


def _instaloader_failure_reason(error: Exception) -> str:
    name = type(error).__name__
    if name == "TooManyRequestsException":
        return "rate_limited"
    if name in {"LoginRequiredException", "QueryReturnedForbiddenException"}:
        return "blocked"
    if name in {"QueryReturnedNotFoundException", "ProfileNotExistsException"}:
        return "not_found"
    if name == "ConnectionException":
        return "connection"
    if isinstance(error, TimeoutError):
        return "timeout"
    if name == "HTTPError":
        status = getattr(getattr(error, "response", None), "status_code", None)
        if status == 429:
            return "rate_limited"
        if status in {401, 403}:
            return "blocked"
        if status == 404:
            return "not_found"
    return "failed"


def download_with_instaloader(
    url: str,
    *,
    dest_dir: Path | str,
    cookies_file: str | Path | None = None,
    timeout_s: float = 120.0,
) -> Path:
    """Stream post.video_url to {shortcode}.mp4 using instaloader as a fallback."""
    shortcode = shortcode_from_url(url)
    if shortcode is None:
        raise DownloadError(
            "unsupported_url", "could not determine the reel shortcode for instaloader"
        )
    try:
        import instaloader
    except ImportError as error:
        raise DownloadError(
            "unavailable",
            "instaloader is not installed; run: python -m pip install '.[download]'",
        ) from error

    destination = Path(dest_dir)
    destination.mkdir(parents=True, exist_ok=True)
    target = destination / f"{shortcode}.mp4"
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
        video_url = post.video_url
        if not video_url:
            raise DownloadError("no_video", "instaloader found no video for this post")
        session = getattr(loader.context, "_session", None)
        if session is None:
            raise DownloadError("unavailable", "instaloader has no HTTP session")
        response = session.get(video_url, stream=True, timeout=float(timeout_s))
        try:
            response.raise_for_status()
            with target.open("wb") as handle:
                for chunk in response.iter_content(chunk_size=64 * 1024):
                    if chunk:
                        handle.write(chunk)
        finally:
            close = getattr(response, "close", None)
            if callable(close):
                close()
        if not target.is_file() or target.stat().st_size == 0:
            raise DownloadError("empty_media", "instaloader downloaded no video bytes")
        return target
    except DownloadError:
        target.unlink(missing_ok=True)
        raise
    except Exception as error:
        target.unlink(missing_ok=True)
        reason = _instaloader_failure_reason(error)
        _LOGGER.warning("instaloader fallback failed (%s)", reason)
        raise DownloadError(
            reason, f"instaloader failed ({type(error).__name__})"
        ) from error
