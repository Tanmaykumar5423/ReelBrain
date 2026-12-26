"""Instagram URL extraction, normalization, and share-link resolution."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import urlsplit

import httpx

_INSTAGRAM_URL = re.compile(
    r"(?i)(?<![\w@])https?://(?:www\.)?instagram\.com"
    r"/(?:reel|reels|p|tv)/[A-Za-z0-9_-]+/?(?:\?[^\s<>\"]*)?"
    r"|(?<![\w@])https?://instagr\.am"
    r"/(?:reel|reels|p|tv)/[A-Za-z0-9_-]+/?(?:\?[^\s<>\"]*)?"
    r"|(?<![\w@])https?://(?:www\.)?instagram\.com/share/reel/"
    r"[A-Za-z0-9_-]+/?(?:\?[^\s<>\"]*)?"
)
_SHORTCODE = re.compile(r"^[A-Za-z0-9_-]+$")
ShareResolver = Callable[[str], str]


class UnresolvedShareLink(ValueError):
    """Raised when an Instagram share URL cannot be resolved."""


@dataclass(frozen=True)
class ReelURL:
    """A normalized Instagram reel or post URL."""

    shortcode: str
    canonical: str


def _resolve_share_link(url: str) -> str:
    try:
        response = httpx.get(url, follow_redirects=True, timeout=10.0)
        response.raise_for_status()
        return str(response.url)
    except (httpx.HTTPError, TimeoutError, OSError) as error:
        raise UnresolvedShareLink(f"could not resolve share URL: {url}") from error


def normalize_url(
    url: str,
    *,
    share_resolver: ShareResolver | None = None,
) -> ReelURL:
    """Normalize one supported Instagram URL to its canonical form."""
    candidate = url.strip()
    if not re.match(r"(?i)^https?://", candidate):
        candidate = f"https://{candidate}"
    parsed = urlsplit(candidate)
    host = (parsed.hostname or "").lower().rstrip(".")
    if host not in {"instagram.com", "www.instagram.com", "instagr.am"}:
        raise ValueError("URL is not an Instagram URL")

    parts = [part for part in parsed.path.split("/") if part]
    if len(parts) < 2:
        raise ValueError("URL is not a supported Instagram reel URL")
    kind, shortcode = parts[0].lower(), parts[1]
    if kind == "share" and len(parts) >= 3 and parts[1].lower() == "reel":
        resolver = share_resolver or _resolve_share_link
        try:
            resolved = resolver(candidate)
        except (TimeoutError, OSError, httpx.HTTPError, ValueError) as error:
            raise UnresolvedShareLink(
                f"could not resolve share URL: {candidate}"
            ) from error
        return normalize_url(resolved, share_resolver=share_resolver)

    if kind not in {"reel", "reels", "p", "tv"} or not _SHORTCODE.fullmatch(shortcode):
        raise ValueError("URL is not a supported Instagram reel URL")
    canonical_kind = "p" if kind in {"p", "tv"} else "reel"
    return ReelURL(
        shortcode=shortcode,
        canonical=f"https://www.instagram.com/{canonical_kind}/{shortcode}/",
    )


def extract_reels(
    text: str,
    *,
    share_resolver: ShareResolver | None = None,
) -> list[ReelURL]:
    """Extract supported Instagram URLs, preserving order and removing duplicates."""
    results: list[ReelURL] = []
    seen: set[str] = set()
    for match in _INSTAGRAM_URL.finditer(text):
        try:
            result = normalize_url(match.group(0), share_resolver=share_resolver)
        except (ValueError, UnresolvedShareLink):
            continue
        if result.shortcode not in seen:
            seen.add(result.shortcode)
            results.append(result)
    return results
