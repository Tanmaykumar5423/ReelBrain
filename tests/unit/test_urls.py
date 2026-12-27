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


@pytest.mark.parametrize(
    ("url", "canonical"),
    [
        (
            "https://www.facebook.com/reel/636216875539019",
            "https://www.facebook.com/reel/636216875539019/",
        ),
        (
            "https://m.facebook.com/reel/636216875539019/?ref=share",
            "https://www.facebook.com/reel/636216875539019/",
        ),
        (
            "https://web.facebook.com/reel/636216875539019/",
            "https://www.facebook.com/reel/636216875539019/",
        ),
        (
            "https://www.facebook.com/reels/636216875539019/",
            "https://www.facebook.com/reel/636216875539019/",
        ),
        (
            "HTTPS://WWW.FACEBOOK.COM/reel/636216875539019/",
            "https://www.facebook.com/reel/636216875539019/",
        ),
        (
            "facebook.com/reel/636216875539019",
            "https://www.facebook.com/reel/636216875539019/",
        ),
        (
            "https://www.facebook.com/watch/?v=636216875539019",
            "https://www.facebook.com/watch/?v=636216875539019",
        ),
        (
            "https://www.facebook.com/watch?v=636216875539019&ref=share",
            "https://www.facebook.com/watch/?v=636216875539019",
        ),
        (
            "https://www.facebook.com/video.php?v=636216875539019",
            "https://www.facebook.com/watch/?v=636216875539019",
        ),
        (
            "https://www.facebook.com/creator/videos/636216875539019/",
            "https://www.facebook.com/watch/?v=636216875539019",
        ),
    ],
)
def test_normalizes_facebook_reel_variants(url: str, canonical: str) -> None:
    result = normalize_url(url)

    assert result.shortcode == "fb_636216875539019"
    assert result.canonical == canonical
    assert result.platform == "facebook"


@pytest.mark.parametrize(
    "url",
    [
        "https://www.facebook.com/share/r/1CGJMSBwjW/",
        "https://www.facebook.com/share/r/1CGJMSBwjW/?ref=share",
        "https://m.facebook.com/share/v/SHARE_CODE/",
        "https://fb.watch/shareCode/",
        "fb.watch/shareCode",
    ],
)
def test_resolves_facebook_share_links(url: str) -> None:
    seen: list[str] = []

    def resolver(candidate: str) -> str:
        seen.append(candidate)
        return "https://www.facebook.com/reel/1124406203414707/?rdid=abc"

    result = normalize_url(url, share_resolver=resolver)

    assert result.shortcode == "fb_1124406203414707"
    assert result.canonical == "https://www.facebook.com/reel/1124406203414707/"
    assert result.platform == "facebook"
    assert len(seen) == 1


def test_facebook_share_failure_and_cross_platform_redirect_are_rejected() -> None:
    with pytest.raises(UnresolvedShareLink):
        normalize_url(
            "https://www.facebook.com/share/r/SHARE1/",
            share_resolver=lambda _: (_ for _ in ()).throw(TimeoutError()),
        )
    with pytest.raises(UnresolvedShareLink):
        normalize_url(
            "https://www.facebook.com/share/r/SHARE1/",
            share_resolver=lambda _: "https://www.instagram.com/reel/REAL1/",
        )
    with pytest.raises(UnresolvedShareLink):
        normalize_url(
            "https://www.instagram.com/share/reel/SHARE1",
            share_resolver=lambda _: "https://www.facebook.com/reel/123/",
        )
    with pytest.raises(UnresolvedShareLink):
        normalize_url(
            "https://www.facebook.com/share/r/LOOP/",
            share_resolver=lambda _: "https://www.facebook.com/share/r/LOOP2/",
        )


def test_extracts_mixed_instagram_and_facebook_links_in_order() -> None:
    text = (
        "First https://www.facebook.com/reel/111, then "
        "https://instagram.com/reel/ONE/?a=1, then "
        "https://www.facebook.com/watch?v=111&ref=share and "
        "https://www.facebook.com/reel/222."
    )

    reels = extract_reels(text)

    assert [(reel.platform, reel.shortcode) for reel in reels] == [
        ("facebook", "fb_111"),
        ("instagram", "ONE"),
        ("facebook", "fb_222"),
    ]
    assert [reel.canonical for reel in reels] == [
        "https://www.facebook.com/reel/111/",
        "https://www.instagram.com/reel/ONE/",
        "https://www.facebook.com/reel/222/",
    ]


def test_extracts_facebook_share_links_with_injected_resolver() -> None:
    text = "see https://www.facebook.com/share/r/SHARE1/ and https://fb.watch/CLIP2/"
    resolved = {
        "https://www.facebook.com/share/r/SHARE1/": (
            "https://www.facebook.com/reel/111/?ref=share"
        ),
        "https://fb.watch/CLIP2/": "https://www.facebook.com/reel/222/",
    }

    reels = extract_reels(text, share_resolver=resolved.__getitem__)

    assert [reel.shortcode for reel in reels] == ["fb_111", "fb_222"]


def test_extracts_watch_url_followed_by_sentence_punctuation() -> None:
    text = (
        "Watch https://www.facebook.com/watch/?v=123456789! "
        "Or https://www.facebook.com/watch/?v=987654321."
    )

    assert [reel.shortcode for reel in extract_reels(text)] == [
        "fb_123456789",
        "fb_987654321",
    ]


@pytest.mark.parametrize(
    "text",
    [
        "https://www.facebook.com/creator/reels/",
        "https://www.facebook.com/profile.php?id=123&sk=reels_tab",
        "https://www.facebook.com/reel/123abc/",
        "https://www.facebook.com/reel/123/extra",
        "https://www.facebook.com/watch?v=not-a-number",
        "https://www.facebook.com.evil.com/reel/123/",
        "https://notfacebook.com/reel/123/",
        "https://facebook.com@evil.com/reel/123/",
    ],
)
def test_ignores_unsupported_facebook_urls(text: str) -> None:
    assert extract_reels(text) == []
