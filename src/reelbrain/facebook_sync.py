"""Optional Facebook profile/channel Reel URL discovery through Selenium."""

from __future__ import annotations

import time
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from reelbrain.urls import ReelURL, UnresolvedShareLink, normalize_url

DEFAULT_SCROLL_PAUSE_S = 3.0
DEFAULT_INITIAL_PAUSE_S = 3.0
DEFAULT_MAX_SCROLLS = 100
_FACEBOOK_HOSTS = ("facebook.com", "fb.com")
_REELS_SEGMENTS = {"reel", "reels", "videos"}


class FacebookSyncError(RuntimeError):
    """A typed Facebook channel-sync failure."""

    def __init__(self, reason: str, message: str) -> None:
        super().__init__(message)
        self.reason = reason


def _clean_url(url: str) -> str:
    return str(url).strip().replace('"', "").replace("'", "").strip()


def normalize_channel_url(url: str) -> str:
    """Return a URL pointing at a Facebook profile/page Reels tab."""
    text = _clean_url(url)
    if not text:
        raise ValueError("Facebook profile URL must not be empty.")
    if "://" not in text:
        text = f"https://{text}"
    parts = urlsplit(text)
    scheme = parts.scheme.lower()
    if scheme not in {"http", "https"}:
        raise ValueError("Facebook profile URL must use http or https.")
    if parts.username is not None or parts.password is not None:
        raise ValueError("Not a Facebook profile URL.")
    host = (parts.hostname or "").lower().rstrip(".")
    if not any(host == name or host.endswith(f".{name}") for name in _FACEBOOK_HOSTS):
        raise ValueError("Not a Facebook profile URL.")
    segments = [segment for segment in parts.path.split("/") if segment]
    if not segments:
        raise ValueError("Not a Facebook profile URL.")
    lowered = {segment.lower() for segment in segments}
    query_items = parse_qsl(parts.query, keep_blank_values=True)
    query_map = {key.lower(): value for key, value in query_items}
    if lowered & _REELS_SEGMENTS or query_map.get("sk", "").lower() == "reels_tab":
        return urlunsplit(parts)

    path = parts.path
    query = parts.query
    if segments[0].lower() in {"profile.php", "people"}:
        query_items = [
            (key, value) for key, value in query_items if key.lower() != "sk"
        ]
        query_items.append(("sk", "reels_tab"))
        query = urlencode(query_items)
    elif len(segments) == 1:
        path = f"/{segments[0]}/reels"
    return urlunsplit(
        (parts.scheme or "https", parts.netloc, path, query, parts.fragment)
    )


def looks_shell_truncated(url: str) -> bool:
    """True when a profile URL looks cut off before its reels-tab query."""
    text = _clean_url(url)
    if "://" not in text:
        text = f"https://{text}"
    parts = urlsplit(text)
    if not parts.query:
        return False
    keys = [key.lower() for key, _ in parse_qsl(parts.query)]
    return parts.path.lower().endswith("/profile.php") and keys == ["id"]


def _reel_from_href(href: str | None) -> ReelURL | None:
    if not href or "/reel/" not in href.lower():
        return None
    try:
        reel = normalize_url(href)
    except (ValueError, UnresolvedShareLink):
        return None
    return reel if reel.platform == "facebook" else None


def extract_facebook_reels(
    hrefs: Iterable[str],
    *,
    limit: int | None = None,
) -> list[ReelURL]:
    """Normalize and deduplicate Facebook Reel hrefs, preserving discovery order."""
    results: list[ReelURL] = []
    if limit is not None and limit <= 0:
        return results
    seen: set[str] = set()
    for href in hrefs:
        reel = _reel_from_href(href)
        if reel is None or reel.shortcode in seen:
            continue
        seen.add(reel.shortcode)
        results.append(reel)
        if limit is not None and len(results) >= limit:
            break
    return results


def scrape_reel_urls(
    driver: Any,
    channel_url: str,
    *,
    limit: int | None = None,
    max_scrolls: int = DEFAULT_MAX_SCROLLS,
    scroll_pause_s: float = DEFAULT_SCROLL_PAUSE_S,
    initial_pause_s: float = DEFAULT_INITIAL_PAUSE_S,
    wait_for_ready: Callable[[], None] | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> list[ReelURL]:
    """Open a channel Reels tab, scroll to lazy-load items, and collect Reel URLs."""
    if max_scrolls <= 0:
        raise ValueError("max_scrolls must be positive")
    if limit is not None and limit <= 0:
        raise ValueError("limit must be positive")

    driver.get(channel_url)
    sleep(initial_pause_s)
    if wait_for_ready is not None:
        wait_for_ready()

    found: list[ReelURL] = []
    seen: set[str] = set()

    def collect_new() -> bool:
        for element in driver.find_elements("css selector", "a"):
            reel = _reel_from_href(element.get_attribute("href"))
            if reel is None or reel.shortcode in seen:
                continue
            seen.add(reel.shortcode)
            found.append(reel)
            if limit is not None and len(found) >= limit:
                return True
        return False

    previous_position: Any = -1
    for _ in range(max_scrolls):
        if collect_new() or (limit is not None and len(found) >= limit):
            return found
        driver.execute_script("window.scrollTo(0, document.body.scrollHeight);")
        sleep(scroll_pause_s)
        position = driver.execute_script("return window.pageYOffset;")
        if position == previous_position:
            collect_new()
            break
        previous_position = position
    else:
        collect_new()
    return found


def create_chrome_driver(profile_dir: Path | str) -> Any:
    """Create a Chrome WebDriver using a persistent profile directory."""
    try:
        from selenium import webdriver
        from selenium.webdriver.chrome.options import Options
    except ImportError as error:
        raise FacebookSyncError(
            "unavailable",
            "selenium is not installed; run: python -m pip install "
            "'reelbrain[facebook]'",
        ) from error

    profile_path = Path(profile_dir)
    try:
        profile_path.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        raise FacebookSyncError(
            "profile", f"could not create Chrome profile directory: {profile_path}"
        ) from error
    try:
        options = Options()
        options.add_argument(f"--user-data-dir={profile_path.resolve()}")
        return webdriver.Chrome(options=options)
    except Exception as error:
        raise FacebookSyncError(
            "browser", f"could not start Chrome with Selenium ({type(error).__name__})"
        ) from error
