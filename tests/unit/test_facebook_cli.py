from __future__ import annotations

import csv
import io
from pathlib import Path
from types import SimpleNamespace

import pytest

from reelbrain import facebook_cli
from reelbrain.db.connection import connect as real_connect
from reelbrain.facebook_sync import FacebookSyncError
from reelbrain.urls import normalize_url


def _settings(tmp_path: Path) -> SimpleNamespace:
    return SimpleNamespace(app=SimpleNamespace(data_dir=tmp_path / "data"))


def _reels(*ids: str):
    return [
        normalize_url(f"https://www.facebook.com/reel/{video_id}/") for video_id in ids
    ]


class FakeDriver:
    def __init__(self) -> None:
        self.quit_calls = 0

    def quit(self) -> None:
        self.quit_calls += 1


class FakeFactory:
    def __init__(self, driver=None, error: Exception | None = None) -> None:
        self.driver = driver
        self.error = error
        self.profile_dirs: list[Path] = []

    def __call__(self, profile_dir: Path):
        self.profile_dirs.append(profile_dir)
        if self.error is not None:
            raise self.error
        return self.driver


class FakeScrape:
    def __init__(
        self,
        reels=None,
        error: Exception | None = None,
        *,
        call_ready: bool = False,
    ) -> None:
        self.reels = list(reels or [])
        self.error = error
        self.call_ready = call_ready
        self.calls: list[tuple] = []

    def __call__(self, driver, channel_url, **kwargs):
        self.calls.append((driver, channel_url, kwargs))
        if self.call_ready and kwargs.get("wait_for_ready") is not None:
            kwargs["wait_for_ready"]()
        if self.error is not None:
            raise self.error
        return list(self.reels)


def test_cli_collects_urls_after_login_pause_and_prints_them(
    monkeypatch, tmp_path: Path, capsys
) -> None:
    driver = FakeDriver()
    factory = FakeFactory(driver)
    scrape = FakeScrape(_reels("111", "222"), call_ready=True)
    monkeypatch.setattr(facebook_cli, "scrape_reel_urls", scrape)
    prompts: list[str] = []

    def input_func(prompt: str) -> str:
        prompts.append(prompt)
        return ""

    code = facebook_cli.main(
        [
            "https://www.facebook.com/creator",
            "--limit",
            "2",
            "--scroll-pause",
            "0.25",
            "--max-scrolls",
            "7",
        ],
        settings=_settings(tmp_path),
        driver_factory=factory,
        input_func=input_func,
    )

    assert code == 0
    assert factory.profile_dirs == [tmp_path / "data" / "facebook-chrome-profile"]
    assert len(scrape.calls) == 1
    called_driver, channel_url, kwargs = scrape.calls[0]
    assert called_driver is driver
    assert channel_url == "https://www.facebook.com/creator/reels"
    assert kwargs["limit"] == 2
    assert kwargs["scroll_pause_s"] == 0.25
    assert kwargs["max_scrolls"] == 7
    assert callable(kwargs["wait_for_ready"])
    assert prompts == ["Press Enter to start scrolling and collecting reels... "]
    assert driver.quit_calls == 1
    output = capsys.readouterr().out
    assert "If you are not logged in" in output
    assert "https://www.facebook.com/reel/111/" in output
    assert "https://www.facebook.com/reel/222/" in output


def test_cli_no_wait_and_custom_profile_dir_and_truncated_url_warning(
    monkeypatch, tmp_path: Path, capsys
) -> None:
    driver = FakeDriver()
    factory = FakeFactory(driver)
    scrape = FakeScrape(_reels("333"))
    monkeypatch.setattr(facebook_cli, "scrape_reel_urls", scrape)
    custom_profile = tmp_path / "chrome-profile"

    code = facebook_cli.main(
        [
            "https://www.facebook.com/profile.php?id=123",
            "--no-wait",
            "--profile-dir",
            str(custom_profile),
            "--limit",
            "5",
            "--max-scrolls",
            "9",
        ],
        settings=_settings(tmp_path),
        driver_factory=factory,
    )

    assert code == 0
    assert factory.profile_dirs == [custom_profile]
    _, channel_url, kwargs = scrape.calls[0]
    assert channel_url == "https://www.facebook.com/profile.php?id=123&sk=reels_tab"
    assert kwargs["wait_for_ready"] is None
    assert kwargs["limit"] == 5
    assert kwargs["max_scrolls"] == 9
    assert driver.quit_calls == 1
    captured = capsys.readouterr()
    assert "looks truncated" in captured.err
    assert "https://www.facebook.com/reel/333/" in captured.out


def test_cli_writes_csv(monkeypatch, tmp_path: Path, capsys) -> None:
    driver = FakeDriver()
    monkeypatch.setattr(
        facebook_cli,
        "scrape_reel_urls",
        FakeScrape(_reels("111", "222")),
    )
    csv_path = tmp_path / "out" / "reels.csv"

    code = facebook_cli.main(
        [
            "https://www.facebook.com/creator",
            "--csv",
            str(csv_path),
            "--no-wait",
        ],
        settings=_settings(tmp_path),
        driver_factory=FakeFactory(driver),
    )

    assert code == 0
    assert csv_path.is_file()
    rows = list(csv.reader(io.StringIO(csv_path.read_text(encoding="utf-8"))))
    assert rows == [
        ["https://www.facebook.com/reel/111/"],
        ["https://www.facebook.com/reel/222/"],
    ]
    assert driver.quit_calls == 1
    output = capsys.readouterr().out
    assert f"Saved 2 reel URL(s) to {csv_path}" in output


def test_cli_import_queues_once_and_deduplicates_on_repeat(
    monkeypatch, tmp_path: Path, capsys
) -> None:
    monkeypatch.setattr(
        facebook_cli,
        "connect",
        lambda path: real_connect(path, load_vector_extension=False),
    )
    reels = _reels("111", "222")
    driver = FakeDriver()
    csv_path = tmp_path / "out" / "reels.csv"
    monkeypatch.setattr(facebook_cli, "scrape_reel_urls", FakeScrape(reels))

    code = facebook_cli.main(
        [
            "https://www.facebook.com/creator",
            "--import",
            "--csv",
            str(csv_path),
            "--no-wait",
        ],
        settings=_settings(tmp_path),
        driver_factory=FakeFactory(driver),
    )

    assert code == 0
    assert driver.quit_calls == 1
    first_output = capsys.readouterr().out
    assert "Import complete: found 2, new 2, already saved 0." in first_output
    database_path = tmp_path / "data" / "reelbrain.db"
    connection = real_connect(database_path, load_vector_extension=False)
    try:
        rows = [
            (row["shortcode"], row["url"], row["source"])
            for row in connection.execute(
                "SELECT shortcode, url, source FROM reels ORDER BY id"
            )
        ]
        assert rows == [
            (
                "fb_111",
                "https://www.facebook.com/reel/111/",
                "import",
            ),
            (
                "fb_222",
                "https://www.facebook.com/reel/222/",
                "import",
            ),
        ]
        assert connection.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == 2
        assert (
            connection.execute("SELECT DISTINCT priority FROM jobs").fetchone()[0] == 0
        )
    finally:
        connection.close()

    second_driver = FakeDriver()
    monkeypatch.setattr(facebook_cli, "scrape_reel_urls", FakeScrape(reels))
    code = facebook_cli.main(
        ["https://www.facebook.com/creator", "--import", "--no-wait"],
        settings=_settings(tmp_path),
        driver_factory=FakeFactory(second_driver),
    )

    assert code == 0
    assert second_driver.quit_calls == 1
    assert (
        "Import complete: found 2, new 0, already saved 2." in capsys.readouterr().out
    )
    connection = real_connect(database_path, load_vector_extension=False)
    try:
        assert connection.execute("SELECT COUNT(*) FROM reels").fetchone()[0] == 2
        assert connection.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == 2
    finally:
        connection.close()


def test_cli_returns_nonzero_when_no_reels_are_found(
    monkeypatch, tmp_path: Path, capsys
) -> None:
    driver = FakeDriver()
    monkeypatch.setattr(facebook_cli, "scrape_reel_urls", FakeScrape([]))

    code = facebook_cli.main(
        ["https://www.facebook.com/creator", "--no-wait"],
        settings=_settings(tmp_path),
        driver_factory=FakeFactory(driver),
    )

    assert code == 1
    assert driver.quit_calls == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "No Facebook reels found" in captured.err


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (
            FacebookSyncError("unavailable", "selenium missing"),
            "error: selenium missing",
        ),
        (
            OSError("secret path detail"),
            "could not prepare the Chrome profile (OSError)",
        ),
    ],
)
def test_cli_maps_driver_factory_failures(
    monkeypatch, tmp_path: Path, capsys, error: Exception, expected: str
) -> None:
    factory = FakeFactory(FakeDriver(), error=error)
    scrape = FakeScrape(_reels("111"))
    monkeypatch.setattr(facebook_cli, "scrape_reel_urls", scrape)

    code = facebook_cli.main(
        ["https://www.facebook.com/creator"],
        settings=_settings(tmp_path),
        driver_factory=factory,
    )

    assert code == 1
    assert scrape.calls == []
    captured = capsys.readouterr()
    assert expected in captured.err
    assert "secret path detail" not in captured.err


def test_cli_maps_scrape_failures_and_always_quits_driver(
    monkeypatch, tmp_path: Path, capsys
) -> None:
    cases = [
        (FacebookSyncError("browser", "scrape failed"), "error: scrape failed"),
        (
            RuntimeError("secret-cookie-value"),
            "Facebook scraping failed (RuntimeError)",
        ),
    ]
    for error, expected in cases:
        driver = FakeDriver()
        monkeypatch.setattr(facebook_cli, "scrape_reel_urls", FakeScrape(error=error))

        code = facebook_cli.main(
            ["https://www.facebook.com/creator"],
            settings=_settings(tmp_path),
            driver_factory=FakeFactory(driver),
        )

        assert code == 1
        assert driver.quit_calls == 1
        captured = capsys.readouterr()
        assert expected in captured.err
        assert "secret-cookie-value" not in captured.err


def test_cli_rejects_non_facebook_url_without_starting_browser(
    tmp_path: Path, capsys
) -> None:
    factory = FakeFactory(FakeDriver())

    code = facebook_cli.main(
        ["https://example.com/creator"],
        settings=_settings(tmp_path),
        driver_factory=factory,
    )

    assert code == 2
    assert factory.profile_dirs == []
    assert "Not a Facebook profile URL" in capsys.readouterr().err


def test_cli_reports_missing_config_without_starting_browser(
    monkeypatch, tmp_path: Path, capsys
) -> None:
    import reelbrain.config as config_module

    monkeypatch.setattr(config_module, "load_dotenv", lambda *args, **kwargs: False)
    factory = FakeFactory(FakeDriver())

    code = facebook_cli.main(
        [
            "https://www.facebook.com/creator",
            "--config",
            str(tmp_path / "missing.yaml"),
        ],
        driver_factory=factory,
    )

    assert code == 2
    assert factory.profile_dirs == []
    assert "could not load config.yaml" in capsys.readouterr().err


def test_cli_maps_csv_write_failure(monkeypatch, tmp_path: Path, capsys) -> None:
    driver = FakeDriver()
    monkeypatch.setattr(facebook_cli, "scrape_reel_urls", FakeScrape(_reels("111")))
    csv_dir = tmp_path / "csv-dir"
    csv_dir.mkdir()

    code = facebook_cli.main(
        ["https://www.facebook.com/creator", "--csv", str(csv_dir)],
        settings=_settings(tmp_path),
        driver_factory=FakeFactory(driver),
    )

    assert code == 1
    assert driver.quit_calls == 1
    captured = capsys.readouterr()
    assert "could not write CSV" in captured.err
    assert captured.out == ""


def test_cli_maps_database_and_queue_failures(
    monkeypatch, tmp_path: Path, capsys
) -> None:
    def broken_connect(_):
        raise RuntimeError("secret db detail")

    monkeypatch.setattr(facebook_cli, "connect", broken_connect)
    driver = FakeDriver()
    monkeypatch.setattr(facebook_cli, "scrape_reel_urls", FakeScrape(_reels("111")))
    code = facebook_cli.main(
        ["https://www.facebook.com/creator", "--import"],
        settings=_settings(tmp_path),
        driver_factory=FakeFactory(driver),
    )
    assert code == 1
    assert driver.quit_calls == 1
    captured = capsys.readouterr()
    assert "could not open ReelBrain database (RuntimeError)" in captured.err
    assert "secret db detail" not in captured.err

    def broken_import(reels, connection):
        raise RuntimeError("secret queue detail")

    monkeypatch.setattr(
        facebook_cli,
        "connect",
        lambda path: real_connect(":memory:", load_vector_extension=False),
    )
    monkeypatch.setattr(facebook_cli, "import_reels", broken_import)
    second_driver = FakeDriver()
    code = facebook_cli.main(
        ["https://www.facebook.com/creator", "--import"],
        settings=_settings(tmp_path),
        driver_factory=FakeFactory(second_driver),
    )
    assert code == 1
    assert second_driver.quit_calls == 1
    captured = capsys.readouterr()
    assert "could not queue reels (RuntimeError)" in captured.err
    assert "secret queue detail" not in captured.err


@pytest.mark.parametrize(
    "args",
    [
        [],
        ["https://www.facebook.com/creator", "--limit", "0"],
        ["https://www.facebook.com/creator", "--limit", "abc"],
        ["https://www.facebook.com/creator", "--scroll-pause", "0"],
        ["https://www.facebook.com/creator", "--max-scrolls", "-1"],
    ],
)
def test_cli_rejects_bad_arguments(tmp_path: Path, capsys, args: list[str]) -> None:
    factory = FakeFactory(FakeDriver())

    code = facebook_cli.main(
        args,
        settings=_settings(tmp_path),
        driver_factory=factory,
    )

    assert code == 2
    assert factory.profile_dirs == []
    assert capsys.readouterr().out == ""


def test_cli_help_exits_zero_without_driver(tmp_path: Path, capsys) -> None:
    factory = FakeFactory(FakeDriver())

    code = facebook_cli.main(
        ["--help"],
        settings=_settings(tmp_path),
        driver_factory=factory,
    )

    assert code == 0
    assert factory.profile_dirs == []
    output = capsys.readouterr().out
    assert "reelbrain facebook-reels" in output
    assert "--import" in output
    assert "--csv" in output
    assert "--profile-dir" in output
