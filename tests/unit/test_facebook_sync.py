from __future__ import annotations

import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

from reelbrain.facebook_sync import (
    FacebookSyncError,
    create_chrome_driver,
    extract_facebook_reels,
    looks_shell_truncated,
    normalize_channel_url,
    scrape_reel_urls,
)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (
            "https://www.facebook.com/creator",
            "https://www.facebook.com/creator/reels",
        ),
        (
            "www.facebook.com/creator/",
            "https://www.facebook.com/creator/reels",
        ),
        (
            "https://m.facebook.com/creator",
            "https://m.facebook.com/creator/reels",
        ),
        (
            "https://www.facebook.com/creator/reels",
            "https://www.facebook.com/creator/reels",
        ),
        (
            "https://www.facebook.com/creator/reels/?ref=share",
            "https://www.facebook.com/creator/reels/?ref=share",
        ),
        (
            "https://www.facebook.com/creator/reel/123/",
            "https://www.facebook.com/creator/reel/123/",
        ),
        (
            "https://www.facebook.com/creator/videos",
            "https://www.facebook.com/creator/videos",
        ),
        (
            "https://www.facebook.com/profile.php?id=123",
            "https://www.facebook.com/profile.php?id=123&sk=reels_tab",
        ),
        (
            "https://www.facebook.com/profile.php?id=123&foo=bar",
            "https://www.facebook.com/profile.php?id=123&foo=bar&sk=reels_tab",
        ),
        (
            "https://www.facebook.com/profile.php?id=123&sk=about",
            "https://www.facebook.com/profile.php?id=123&sk=reels_tab",
        ),
        (
            "https://www.facebook.com/profile.php?id=123&sk=reels_tab",
            "https://www.facebook.com/profile.php?id=123&sk=reels_tab",
        ),
        (
            "https://www.facebook.com/people/Some-One/123/",
            "https://www.facebook.com/people/Some-One/123/?sk=reels_tab",
        ),
    ],
)
def test_normalize_channel_url_adds_reels_tab(raw: str, expected: str) -> None:
    assert normalize_channel_url(raw) == expected


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "   ",
        "https://www.facebook.com/",
        "https://www.instagram.com/creator",
        "https://facebook.com.evil.com/creator",
        "https://evil.com/www.facebook.com/creator",
        "https://notfacebook.com/creator",
    ],
)
def test_normalize_channel_url_rejects_non_profile_urls(raw: str) -> None:
    with pytest.raises(ValueError):
        normalize_channel_url(raw)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("https://www.facebook.com/profile.php?id=123", True),
        ("https://www.facebook.com/profile.php?id=123&sk=reels_tab", False),
        ("https://www.facebook.com/profile.php?id=123&foo=bar", False),
        ("https://www.facebook.com/profile.php", False),
        ("https://www.facebook.com/creator", False),
    ],
)
def test_looks_shell_truncated(raw: str, expected: bool) -> None:
    assert looks_shell_truncated(raw) is expected


def test_extract_facebook_reels_deduplicates_and_keeps_discovery_order() -> None:
    hrefs = [
        "https://www.facebook.com/reel/111/?s=abc",
        "https://m.facebook.com/reel/222/",
        "https://www.facebook.com/creator/reels/",
        "https://www.facebook.com/reel/111/",
        "https://www.facebook.com/reel/111abc/",
        None,
        "",
    ]

    reels = extract_facebook_reels(hrefs)

    assert [reel.canonical for reel in reels] == [
        "https://www.facebook.com/reel/111/",
        "https://www.facebook.com/reel/222/",
    ]
    assert [reel.shortcode for reel in reels] == ["fb_111", "fb_222"]
    assert all(reel.platform == "facebook" for reel in reels)


def test_extract_facebook_reels_honors_limit() -> None:
    hrefs = [
        "https://www.facebook.com/reel/111/",
        "https://www.facebook.com/reel/222/",
        "https://www.facebook.com/reel/333/",
    ]

    assert [reel.shortcode for reel in extract_facebook_reels(hrefs, limit=2)] == [
        "fb_111",
        "fb_222",
    ]
    assert extract_facebook_reels(hrefs, limit=0) == []


class FakeElement:
    def __init__(self, href: str | None) -> None:
        self.href = href

    def get_attribute(self, name: str) -> str | None:
        assert name == "href"
        return self.href


class FakeDriver:
    def __init__(self, pages: list[list[str | None]], positions: list[float]) -> None:
        self.pages = pages
        self.positions = positions
        self.events: list[tuple] = []
        self.find_calls = 0
        self.scroll_calls = 0
        self.position_index = -1

    def get(self, url: str) -> None:
        self.events.append(("get", url))

    def find_elements(self, by: str, value: str) -> list[FakeElement]:
        assert (by, value) == ("css selector", "a")
        page = self.pages[min(self.find_calls, len(self.pages) - 1)]
        self.find_calls += 1
        self.events.append(("find", self.find_calls))
        return [FakeElement(href) for href in page]

    def execute_script(self, script: str):
        self.events.append(("script", script))
        if "scrollTo" in script:
            self.scroll_calls += 1
            return None
        if "pageYOffset" in script:
            self.position_index += 1
            return self.positions[min(self.position_index, len(self.positions) - 1)]
        raise AssertionError(f"unexpected script: {script}")


def test_scrape_reel_urls_scrolls_and_stops_at_limit() -> None:
    driver = FakeDriver(
        pages=[
            ["https://www.facebook.com/reel/111/"],
            ["https://www.facebook.com/reel/222/"],
        ],
        positions=[100, 200],
    )
    sleeps: list[float] = []
    events: list[str] = []

    original_get = driver.get

    def get(url: str) -> None:
        events.append("get")
        original_get(url)

    driver.get = get  # type: ignore[method-assign]

    def sleep(seconds: float) -> None:
        sleeps.append(seconds)
        events.append("sleep")

    def ready() -> None:
        events.append("ready")

    reels = scrape_reel_urls(
        driver,
        "https://www.facebook.com/creator/reels",
        limit=2,
        max_scrolls=10,
        initial_pause_s=0.5,
        scroll_pause_s=0.25,
        wait_for_ready=ready,
        sleep=sleep,
    )

    assert [reel.shortcode for reel in reels] == ["fb_111", "fb_222"]
    assert driver.events[0] == ("get", "https://www.facebook.com/creator/reels")
    assert events[:3] == ["get", "sleep", "ready"]
    assert sleeps == [0.5, 0.25]
    assert driver.scroll_calls == 1
    assert ("script", "window.scrollTo(0, document.body.scrollHeight);") in (
        driver.events
    )


def test_scrape_reel_urls_collects_after_scroll_stalls() -> None:
    driver = FakeDriver(
        pages=[
            ["https://www.facebook.com/reel/111/"],
            ["https://www.facebook.com/reel/222/"],
            ["https://www.facebook.com/reel/333/"],
        ],
        positions=[0, 0],
    )
    sleeps: list[float] = []

    reels = scrape_reel_urls(
        driver,
        "https://www.facebook.com/creator/reels",
        max_scrolls=5,
        initial_pause_s=0.5,
        scroll_pause_s=0.25,
        sleep=sleeps.append,
    )

    assert [reel.shortcode for reel in reels] == ["fb_111", "fb_222", "fb_333"]
    assert driver.scroll_calls == 2
    assert sleeps == [0.5, 0.25, 0.25]


def test_scrape_reel_urls_collects_top_level_links_without_scrolling() -> None:
    driver = FakeDriver(
        pages=[["https://www.facebook.com/reel/111/"]],
        positions=[0],
    )

    reels = scrape_reel_urls(
        driver,
        "https://www.facebook.com/creator/reels",
        limit=1,
        max_scrolls=5,
        initial_pause_s=0,
        scroll_pause_s=0,
        sleep=lambda _: None,
    )

    assert [reel.shortcode for reel in reels] == ["fb_111"]
    assert driver.scroll_calls == 0


@pytest.mark.parametrize(
    "kwargs",
    [
        {"max_scrolls": 0},
        {"max_scrolls": -1},
        {"limit": 0},
        {"limit": -1},
    ],
)
def test_scrape_reel_urls_validates_options_before_opening_channel(
    kwargs: dict,
) -> None:
    driver = FakeDriver(pages=[[]], positions=[0])

    with pytest.raises(ValueError):
        scrape_reel_urls(
            driver,
            "https://www.facebook.com/creator/reels",
            sleep=lambda _: None,
            **kwargs,
        )

    assert driver.events == []


def test_create_chrome_driver_without_selenium_reports_install_hint(
    monkeypatch, tmp_path: Path
) -> None:
    monkeypatch.setitem(sys.modules, "selenium", None)

    with pytest.raises(FacebookSyncError) as raised:
        create_chrome_driver(tmp_path / "profile")

    assert raised.value.reason == "unavailable"
    assert "pip install" in str(raised.value)
    assert "selenium" in str(raised.value)


def _install_fake_selenium(monkeypatch, chrome) -> list[list[str]]:
    arguments: list[list[str]] = []

    class FakeOptions:
        def __init__(self) -> None:
            self.args: list[str] = []
            arguments.append(self.args)

        def add_argument(self, value: str) -> None:
            self.args.append(value)

    options_module = ModuleType("selenium.webdriver.chrome.options")
    options_module.Options = FakeOptions
    chrome_module = ModuleType("selenium.webdriver.chrome")
    chrome_module.options = options_module
    chrome_module.__path__ = []
    webdriver_module = ModuleType("selenium.webdriver")
    webdriver_module.Chrome = chrome
    webdriver_module.chrome = chrome_module
    webdriver_module.__path__ = []
    selenium_module = ModuleType("selenium")
    selenium_module.webdriver = webdriver_module
    selenium_module.__path__ = []
    monkeypatch.setitem(sys.modules, "selenium", selenium_module)
    monkeypatch.setitem(sys.modules, "selenium.webdriver", webdriver_module)
    monkeypatch.setitem(sys.modules, "selenium.webdriver.chrome", chrome_module)
    monkeypatch.setitem(
        sys.modules, "selenium.webdriver.chrome.options", options_module
    )
    return arguments


def test_create_chrome_driver_uses_persistent_profile(monkeypatch, tmp_path: Path):
    created: list[object] = []
    fake_driver = SimpleNamespace(quit=lambda: None)

    def chrome(options=None):
        created.append(options)
        return fake_driver

    arguments = _install_fake_selenium(monkeypatch, chrome)
    profile = tmp_path / "profile"

    driver = create_chrome_driver(profile)

    assert driver is fake_driver
    assert profile.is_dir()
    assert arguments == [[f"--user-data-dir={profile.resolve()}"]]


def test_create_chrome_driver_maps_browser_and_profile_errors(
    monkeypatch, tmp_path: Path
) -> None:
    def broken_chrome(options=None):
        raise RuntimeError("secret browser detail")

    _install_fake_selenium(monkeypatch, broken_chrome)
    with pytest.raises(FacebookSyncError) as browser:
        create_chrome_driver(tmp_path / "profile")
    assert browser.value.reason == "browser"
    assert "RuntimeError" in str(browser.value)
    assert "secret" not in str(browser.value)

    blocked = tmp_path / "not-a-directory"
    blocked.write_text("x", encoding="utf-8")
    with pytest.raises(FacebookSyncError) as profile:
        create_chrome_driver(blocked)
    assert profile.value.reason == "profile"
