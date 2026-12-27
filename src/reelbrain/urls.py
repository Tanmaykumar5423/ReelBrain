"""Instagram and Facebook Reel URL extraction, normalization, and share links."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal
from urllib.parse import parse_qs, urlsplit

import httpx

_INSTAGRAM_URL = re.compile(
    r"(?i)(?<![\w@])https?://(?:www\.)?instagram\.com"
    r"/(?:reel|reels|p|tv)/[A-Za-z0-9_-]+/?(?:\?[^\s<>\"]*)?"
    r"|(?<![\w@])https?://instagr\.am"
    r"/(?:reel|reels|p|tv)/[A-Za-z0-9_-]+/?(?:\?[^\s<>\"]*)?"
    r"|(?<![\w@])https?://(?:www\.)?instagram\.com/share/reel/"
    r"[A-Za-z0-9_-]+/?(?:\?[^\s<>\"]*)?"
)
_FACEBOOK_URL = re.compile(
    r"(?i)(?<![\w@])https?://(?:"
    r"(?:[a-z0-9-]+\.)*facebook\.com/(?:"
    r"reels?/\d+/?(?![A-Za-z0-9_/-])|"
    r"share/(?:r|v)/[a-z0-9_-]+/?(?![A-Za-z0-9_/-])|"
    r"watch/?(?![A-Za-z0-9_/-])|"
    r"video\.php/?(?![A-Za-z0-9_/-])|"
    r"(?:[a-z0-9._-]+/)?videos/\d+/?(?![A-Za-z0-9_/-])"
    r")"
    r"|fb\.watch/[a-z0-9_-]+/?(?![A-Za-z0-9_/-])"
    r")(?:\?[^\s<>\"')\]}]*(?<![.,;:!?]))?"
)
_SHORTCODE = re.compile(r"^[A-Za-z0-9_-]+$")
ShareResolver = Callable[[str], str]
Platform = Literal["instagram", "facebook"]


class UnresolvedShareLink(ValueError):
    """Raised when an Instagram or Facebook share URL cannot be resolved."""


@dataclass(frozen=True)
class ReelURL:
    """A normalized Instagram or Facebook reel/video URL."""

    shortcode: str
    canonical: str
    platform: Platform = "instagram"


def _resolve_share_link(url: str) -> str:
    try:
        response = httpx.get(url, follow_redirects=True, timeout=10.0)
        response.raise_for_status()
        return str(response.url)
    except (httpx.HTTPError, TimeoutError, OSError) as error:
        raise UnresolvedShareLink(f"could not resolve share URL: {url}") from error


def _resolve_share_url(
    candidate: str,
    *,
    share_resolver: ShareResolver | None,
    share_depth: int,
    expected_platform: Platform,
) -> ReelURL:
    if share_depth >= 2:
        raise UnresolvedShareLink(f"could not resolve share URL: {candidate}")
    resolver = share_resolver or _resolve_share_link
    try:
        resolved = resolver(candidate)
    except (TimeoutError, OSError, httpx.HTTPError, ValueError) as error:
        raise UnresolvedShareLink(
            f"could not resolve share URL: {candidate}"
        ) from error
    if not isinstance(resolved, str) or not resolved.strip():
        raise UnresolvedShareLink(f"could not resolve share URL: {candidate}")
    result = normalize_url(
        resolved,
        share_resolver=share_resolver,
        _share_depth=share_depth + 1,
    )
    if result.platform != expected_platform:
        raise UnresolvedShareLink(f"could not resolve share URL: {candidate}")
    return result


def _normalize_instagram(
    path: str,
    candidate: str,
    *,
    share_resolver: ShareResolver | None,
    share_depth: int,
) -> ReelURL:
    parts = [part for part in path.split("/") if part]
    if len(parts) < 2:
        raise ValueError("URL is not a supported Instagram reel URL")
    kind, shortcode = parts[0].lower(), parts[1]
    if kind == "share" and len(parts) >= 3 and parts[1].lower() == "reel":
        return _resolve_share_url(
            candidate,
            share_resolver=share_resolver,
            share_depth=share_depth,
            expected_platform="instagram",
        )

    if kind not in {"reel", "reels", "p", "tv"} or not _SHORTCODE.fullmatch(shortcode):
        raise ValueError("URL is not a supported Instagram reel URL")
    canonical_kind = "p" if kind in {"p", "tv"} else "reel"
    return ReelURL(
        shortcode=shortcode,
        canonical=f"https://www.instagram.com/{canonical_kind}/{shortcode}/",
        platform="instagram",
    )


def _normalize_facebook(
    parsed_path: str,
    query: str,
    candidate: str,
    *,
    share_resolver: ShareResolver | None,
    share_depth: int,
) -> ReelURL:
    parts = [part for part in parsed_path.split("/") if part]
    if (
        len(parts) >= 3
        and parts[0].lower() == "share"
        and parts[1].lower() in {"r", "v"}
    ):
        return _resolve_share_url(
            candidate,
            share_resolver=share_resolver,
            share_depth=share_depth,
            expected_platform="facebook",
        )

    video_id: str | None = None
    canonical_kind = "reel"
    if len(parts) == 2 and parts[0].lower() in {"reel", "reels"} and parts[1].isdigit():
        video_id = parts[1]
    elif len(parts) == 1 and parts[0].lower() in {"watch", "video.php"}:
        values = parse_qs(query).get("v") or []
        if len(values) == 1 and values[0].isdigit():
            video_id = values[0]
            canonical_kind = "watch"
    elif len(parts) == 2 and parts[0].lower() == "videos" and parts[1].isdigit():
        video_id = parts[1]
        canonical_kind = "watch"
    elif len(parts) == 3 and parts[1].lower() == "videos" and parts[2].isdigit():
        video_id = parts[2]
        canonical_kind = "watch"

    if video_id is None:
        raise ValueError("URL is not a supported Facebook reel URL")
    canonical = (
        f"https://www.facebook.com/reel/{video_id}/"
        if canonical_kind == "reel"
        else f"https://www.facebook.com/watch/?v={video_id}"
    )
    return ReelURL(
        shortcode=f"fb_{video_id}",
        canonical=canonical,
        platform="facebook",
    )


def normalize_url(
    url: str,
    *,
    share_resolver: ShareResolver | None = None,
    _share_depth: int = 0,
) -> ReelURL:
    """Normalize one supported Instagram or Facebook URL to its canonical form."""
    candidate = url.strip()
    if not re.match(r"(?i)^https?://", candidate):
        candidate = f"https://{candidate}"
    parsed = urlsplit(candidate)
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("URL must not contain credentials")
    host = (parsed.hostname or "").lower().rstrip(".")

    if host in {"instagram.com", "www.instagram.com", "instagr.am"}:
        return _normalize_instagram(
            parsed.path,
            candidate,
            share_resolver=share_resolver,
            share_depth=_share_depth,
        )
    if host == "facebook.com" or host.endswith(".facebook.com"):
        return _normalize_facebook(
            parsed.path,
            parsed.query,
            candidate,
            share_resolver=share_resolver,
            share_depth=_share_depth,
        )
    if host == "fb.watch":
        if not [part for part in parsed.path.split("/") if part]:
            raise ValueError("URL is not a supported Facebook reel URL")
        return _resolve_share_url(
            candidate,
            share_resolver=share_resolver,
            share_depth=_share_depth,
            expected_platform="facebook",
        )
    raise ValueError("URL is not an Instagram or Facebook URL")


def extract_reels(
    text: str,
    *,
    share_resolver: ShareResolver | None = None,
) -> list[ReelURL]:
    """Extract supported Instagram/Facebook URLs in order and remove duplicates."""
    results: list[ReelURL] = []
    seen: set[str] = set()
    matches = sorted(
        [*_INSTAGRAM_URL.finditer(text), *_FACEBOOK_URL.finditer(text)],
        key=lambda match: match.start(),
    )
    for match in matches:
        try:
            result = normalize_url(match.group(0), share_resolver=share_resolver)
        except (ValueError, UnresolvedShareLink):
            continue
        if result.shortcode not in seen:
            seen.add(result.shortcode)
            results.append(result)
    return results
