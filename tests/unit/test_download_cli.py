from __future__ import annotations

import subprocess
from pathlib import Path
from types import SimpleNamespace

from reelbrain import download_cli
from reelbrain.download_cli import main

INSTAGRAM_URL = "https://www.instagram.com/reel/ABC/"
SECRET = "secret-cookie-value"


def _cookie_file(tmp_path: Path, name: str = "cookies.txt") -> Path:
    path = tmp_path / name
    path.write_text(
        "# Netscape HTTP Cookie File\n"
        f".instagram.com\tTRUE\t/\tTRUE\t2147483647\tsessionid\t{SECRET}\n",
        encoding="utf-8",
    )
    return path


def _settings(
    tmp_path: Path,
    *,
    cookies_file: str | None = None,
    cookies_from_browser: str | None = None,
    sleep_request_s: str = "5.0-8.0",
) -> SimpleNamespace:
    return SimpleNamespace(
        pipeline=SimpleNamespace(
            cookies_file=cookies_file,
            cookies_from_browser=cookies_from_browser,
            gallerydl_destination=str(tmp_path / "downloads" / "instagram"),
            gallerydl_archive_file=str(tmp_path / "downloads" / "archive.txt"),
            gallerydl_sleep_request_s=sleep_request_s,
        )
    )


class FakeRunner:
    def __init__(self, returncode: int = 0, error: Exception | None = None) -> None:
        self.calls: list[dict] = []
        self.returncode = returncode
        self.error = error

    def __call__(self, **kwargs):
        self.calls.append(kwargs)
        if self.error is not None:
            raise self.error
        return subprocess.CompletedProcess(
            args=kwargs["args"], returncode=self.returncode, stdout="", stderr=""
        )


def test_download_cli_single_url_builds_gallerydl_command(tmp_path: Path) -> None:
    cookies = _cookie_file(tmp_path)
    destination = tmp_path / "out"
    archive = tmp_path / "state" / "archive.txt"
    runner = FakeRunner()

    code = main(
        [
            INSTAGRAM_URL,
            "--cookies",
            str(cookies),
            "--cookies-from-browser",
            "chrome",
            "--destination",
            str(destination),
            "--archive",
            str(archive),
            "--sleep-request",
            "6",
        ],
        settings=_settings(tmp_path),
        runner=runner,
    )

    assert code == 0
    expected = [
        "gallery-dl",
        "--cookies",
        str(cookies),
        "-d",
        str(destination),
        "--download-archive",
        str(archive),
        "--sleep-request",
        "6",
        INSTAGRAM_URL,
    ]
    assert runner.calls == [{"args": expected, "check": False, "timeout": None}]
    assert destination.is_dir()
    assert archive.parent.is_dir()


def test_download_cli_batch_uses_config_defaults_and_cookies(tmp_path: Path) -> None:
    cookies = _cookie_file(tmp_path, "config-cookies.txt")
    urls = tmp_path / "urls.txt"
    urls.write_text(f"{INSTAGRAM_URL}\nhttps://www.instagram.com/p/TWO/\n")
    runner = FakeRunner()
    settings = _settings(
        tmp_path,
        cookies_file=str(cookies),
        cookies_from_browser="chrome",
        sleep_request_s="6.0-9.0",
    )

    code = main(["--input-file", str(urls)], settings=settings, runner=runner)

    assert code == 0
    destination = tmp_path / "downloads" / "instagram"
    archive = tmp_path / "downloads" / "archive.txt"
    assert runner.calls[0]["args"] == [
        "gallery-dl",
        "--cookies",
        str(cookies),
        "-d",
        str(destination),
        "--download-archive",
        str(archive),
        "--sleep-request",
        "6.0-9.0",
        "--input-file",
        str(urls),
    ]
    assert destination.is_dir()
    assert archive.parent.is_dir()


def test_download_cli_profile_normalizes_username_and_prefers_cookies_file(
    tmp_path: Path,
) -> None:
    cookies = _cookie_file(tmp_path, "config-cookies.txt")
    runner = FakeRunner()
    settings = _settings(
        tmp_path,
        cookies_file=str(cookies),
        cookies_from_browser="firefox",
        sleep_request_s="7",
    )

    code = main(["--profile", "@Example.User"], settings=settings, runner=runner)

    assert code == 0
    args = runner.calls[0]["args"]
    assert args == [
        "gallery-dl",
        "--cookies",
        str(cookies),
        "-d",
        str(tmp_path / "downloads" / "instagram"),
        "--download-archive",
        str(tmp_path / "downloads" / "archive.txt"),
        "--sleep-request",
        "7",
        "-o",
        "include=posts,reels,highlights",
        "https://www.instagram.com/Example.User/",
    ]
    assert "--cookies-from-browser" not in args


def test_download_cli_uses_browser_cookies_only_without_cookies_file(
    tmp_path: Path,
) -> None:
    runner = FakeRunner()
    settings = _settings(tmp_path, cookies_file=None, cookies_from_browser="chrome")

    code = main(
        [INSTAGRAM_URL, "--cookies-from-browser", "firefox"],
        settings=settings,
        runner=runner,
    )

    assert code == 0
    args = runner.calls[0]["args"]
    assert args[args.index("--cookies-from-browser") + 1] == "firefox"
    assert "--cookies" not in args


def test_download_cli_validation_errors_return_two_without_running(
    tmp_path: Path, capsys
) -> None:
    runner = FakeRunner()
    settings = _settings(tmp_path)
    cases = [
        ([], "exactly one of a Reel URL"),
        ([INSTAGRAM_URL, "--profile", "@user"], "exactly one of a Reel URL"),
        ([INSTAGRAM_URL, INSTAGRAM_URL], "unrecognized arguments"),
        (["--profile", "bad/name"], "username"),
        ([INSTAGRAM_URL, "--sleep-request", "8-5"], "sleep request range"),
        (["ftp://example.com/reel/ABC/"], "http://"),
        (["--", "-oops"], "http://"),
        ([INSTAGRAM_URL, "--cookies", ""], "path must not be empty"),
        ([INSTAGRAM_URL, "--destination", "  "], "path must not be empty"),
    ]

    for argv, expected in cases:
        code = main(argv, settings=settings, runner=runner)
        captured = capsys.readouterr()
        assert code == 2, argv
        assert expected in captured.err, argv
        assert runner.calls == []


def test_download_cli_missing_input_and_cookie_files_return_two(
    tmp_path: Path, capsys
) -> None:
    runner = FakeRunner()
    settings = _settings(tmp_path)

    code = main(
        ["--input-file", str(tmp_path / "missing-urls.txt")],
        settings=settings,
        runner=runner,
    )
    captured = capsys.readouterr()
    assert code == 2
    assert "input file not found" in captured.err

    code = main(
        [INSTAGRAM_URL, "--cookies", str(tmp_path / "missing-cookies.txt")],
        settings=settings,
        runner=runner,
    )
    captured = capsys.readouterr()
    assert code == 2
    assert "cookies file not found" in captured.err
    assert runner.calls == []


def test_download_cli_runtime_failures_return_one_without_echoing_cookies(
    tmp_path: Path, capsys
) -> None:
    cookies = _cookie_file(tmp_path)
    settings = _settings(tmp_path)
    cases = [
        (
            FakeRunner(returncode=1),
            "gallery-dl exited with code 1",
        ),
        (
            FakeRunner(error=FileNotFoundError("gallery-dl")),
            "gallery-dl is not installed",
        ),
    ]

    for runner, expected in cases:
        code = main(
            [INSTAGRAM_URL, "--cookies", str(cookies)],
            settings=settings,
            runner=runner,
        )
        captured = capsys.readouterr()
        assert code == 1
        assert expected in captured.err
        assert SECRET not in captured.out + captured.err


def test_download_cli_help_returns_zero(capsys) -> None:
    code = main(["--help"])

    captured = capsys.readouterr()
    assert code == 0
    for flag in ("--input-file", "--profile", "--cookies", "--sleep-request"):
        assert flag in captured.out


def test_download_cli_reports_config_error_without_running(
    tmp_path: Path, capsys, monkeypatch
) -> None:
    from reelbrain.config import ConfigError

    runner = FakeRunner()

    def broken_config(_path):
        raise ConfigError("invalid test config")

    monkeypatch.setattr(download_cli, "load_config", broken_config)
    code = main(
        [INSTAGRAM_URL, "--config", str(tmp_path / "missing.yaml")], runner=runner
    )

    captured = capsys.readouterr()
    assert code == 2
    assert "could not load config.yaml" in captured.err
    assert runner.calls == []


def test_main_cli_delegates_download_arguments(monkeypatch) -> None:
    import reelbrain.__main__ as cli

    captured = {}

    def fake_download(argv):
        captured["argv"] = argv
        return 7

    monkeypatch.setattr(download_cli, "main", fake_download)

    code = cli.main(["download", "--profile", "creator", "--cookies", "cookies.txt"])

    assert code == 7
    assert captured["argv"] == ["--profile", "creator", "--cookies", "cookies.txt"]
