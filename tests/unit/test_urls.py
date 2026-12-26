from __future__ import annotations

import pytest

from reelbrain.urls import (
    UnresolvedShareLink,
    extract_reels,
    normalize_url,
)


def test_normalizes_reel_url_and_removes_tracking() -> None:
    result = normalize_url("https://instagram.com/reel/ABC123/?igsh=xyz&utm_source=a")

    assert result.shortcode == "ABC123"
    assert result.canonical == "https://www.instagram.com/reel/ABC123/"


@pytest.mark.parametrize(
    ("url", "canonical"),
    [
        (
            "https://www.instagram.com/reels/ABC123/",
            "https://www.instagram.com/reel/ABC123/",
        ),
        (
            "https://www.instagram.com/p/XYZ_9-/",
            "https://www.instagram.com/p/XYZ_9-/",
        ),
        (
            "https://www.instagram.com/tv/QQQ/",
            "https://www.instagram.com/p/QQQ/",
        ),
        (
            "instagr.am/reel/ABC123",
            "https://www.instagram.com/reel/ABC123/",
        ),
        (
            "HTTPS://WWW.INSTAGRAM.COM/reel/ABC123/",
            "https://www.instagram.com/reel/ABC123/",
        ),
    ],
)
def test_normalizes_supported_variants(url: str, canonical: str) -> None:
    assert normalize_url(url).canonical == canonical


def test_extracts_mixed_text_in_order_and_deduplicates() -> None:
    text = (
        "first https://instagram.com/reel/ONE/?a=1, then "
        "https://www.instagram.com/p/TWO/ and "
        "https://instagram.com/reels/ONE/?b=2"
    )

    assert extract_reels(text) == [
        normalize_url("https://instagram.com/reel/ONE/?a=1"),
        normalize_url("https://www.instagram.com/p/TWO/"),
    ]


def test_resolves_share_link_with_injected_redirect() -> None:
    result = normalize_url(
        "https://instagram.com/share/reel/SHARE1",
        share_resolver=lambda _: "https://instagram.com/reel/REAL1/",
    )

    assert result.shortcode == "REAL1"


def test_share_link_failure_raises_typed_error() -> None:
    with pytest.raises(UnresolvedShareLink):
        normalize_url(
            "https://instagram.com/share/reel/SHARE1",
            share_resolver=lambda _: (_ for _ in ()).throw(TimeoutError()),
        )


@pytest.mark.parametrize(
    "text",
    [
        "",
        "😀" * 100,
        "https://www.instagram.com/username/",
        "https://example.com/reel/ABC123/",
        "https://www.instagram.com.evil.com/reel/ABC123/",
    ],
)
def test_ignores_non_reel_input(text: str) -> None:
    assert extract_reels(text) == []


def test_ignores_100_kb_of_non_url_text() -> None:
    assert extract_reels("x" * 100_000) == []
