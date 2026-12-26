"""gallery-dl companion CLI for single Reels, batch files, and profiles."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from reelbrain.config import ConfigError, load_config
from reelbrain.worker.downloaders import (
    DEFAULT_SLEEP_REQUEST_S,
    DownloadError,
    build_gallerydl_command,
    normalize_profile_username,
    run_gallerydl_command,
    validate_sleep_request,
)

Runner = Callable[..., Any]


class CliInputError(ValueError):
    """Invalid download CLI arguments or missing local input files."""


@dataclass(frozen=True)
class DownloadOptions:
    """Validated options for one gallery-dl invocation."""

    url: str | None
    input_file: Path | None
    profile: str | None
    destination: Path
    archive: Path
    sleep_request_s: str
    cookies_file: Path | None
    cookies_from_browser: str | None


def _non_empty_path(raw: str) -> Path:
    text = raw.strip()
    if not text:
        raise argparse.ArgumentTypeError("path must not be empty")
    return Path(text)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="reelbrain download",
        description=(
            "Download Instagram media with gallery-dl. Provide one Reel URL, "
            "an input file with URLs, or a profile username."
        ),
    )
    parser.add_argument("url", nargs="?", help="One Instagram Reel or post URL")
    parser.add_argument(
        "--input-file",
        type=_non_empty_path,
        help="Text file containing URLs, one per line",
    )
    parser.add_argument(
        "--profile",
        help="Instagram username; includes posts, reels, and highlights",
    )
    parser.add_argument(
        "--cookies",
        type=_non_empty_path,
        help="Local Netscape cookies.txt (preferred over browser cookies)",
    )
    parser.add_argument(
        "--cookies-from-browser",
        help="Browser name for gallery-dl cookies when no cookies.txt is set",
    )
    parser.add_argument(
        "--destination",
        type=_non_empty_path,
        help="Directory for downloaded files (default: config gallerydl_destination)",
    )
    parser.add_argument(
        "--archive",
        type=_non_empty_path,
        help="gallery-dl download archive file (resume/dedupe)",
    )
    parser.add_argument(
        "--sleep-request",
        help="Seconds between requests, e.g. '5.0-8.0' or '6'",
    )
    parser.add_argument(
        "--config",
        type=_non_empty_path,
        default=Path("config.yaml"),
        help="config.yaml used for defaults (default: ./config.yaml)",
    )
    return parser


def _path_value(value: Any, name: str) -> Path:
    text = str(value).strip()
    if not text:
        raise CliInputError(f"{name} must not be empty")
    return Path(text)


def resolve_download_options(
    settings: Any,
    args: argparse.Namespace,
) -> DownloadOptions:
    """Validate CLI modes and files, applying config.yaml defaults."""
    modes = sum(
        value is not None for value in (args.url, args.input_file, args.profile)
    )
    if modes != 1:
        raise CliInputError(
            "provide exactly one of a Reel URL, --input-file, or --profile"
        )

    pipeline = settings.pipeline
    url: str | None = None
    input_file: Path | None = None
    profile: str | None = None

    if args.url is not None:
        url = str(args.url).strip()
        if not url.lower().startswith(("http://", "https://")):
            raise CliInputError("Reel URL must start with http:// or https://")
    elif args.input_file is not None:
        input_file = _path_value(args.input_file, "input file")
        if not input_file.is_file():
            raise CliInputError(f"input file not found: {input_file}")
    else:
        try:
            profile = normalize_profile_username(str(args.profile))
        except ValueError as error:
            raise CliInputError(str(error)) from error

    destination_value = (
        args.destination
        if args.destination is not None
        else getattr(pipeline, "gallerydl_destination", "./data/downloads/instagram")
    )
    destination = _path_value(destination_value, "destination")

    archive_value = (
        args.archive
        if args.archive is not None
        else getattr(pipeline, "gallerydl_archive_file", "./data/downloads/archive.txt")
    )
    archive = _path_value(archive_value, "archive file")

    sleep_value = (
        args.sleep_request
        if args.sleep_request is not None
        else getattr(
            pipeline,
            "gallerydl_sleep_request_s",
            DEFAULT_SLEEP_REQUEST_S,
        )
    )
    try:
        sleep_request_s = validate_sleep_request(str(sleep_value))
    except ValueError as error:
        raise CliInputError(str(error)) from error

    cookies_value = (
        args.cookies
        if args.cookies is not None
        else getattr(pipeline, "cookies_file", None)
    )
    cookies_file: Path | None = None
    if cookies_value is not None and str(cookies_value).strip():
        cookies_file = _path_value(cookies_value, "cookies file")
        if not cookies_file.is_file():
            raise CliInputError(f"cookies file not found: {cookies_file}")

    browser_value = (
        args.cookies_from_browser
        if args.cookies_from_browser is not None
        else getattr(pipeline, "cookies_from_browser", None)
    )
    cookies_from_browser: str | None = None
    if browser_value is not None and str(browser_value).strip():
        cookies_from_browser = str(browser_value).strip()
    elif args.cookies_from_browser is not None:
        raise CliInputError("--cookies-from-browser must not be empty")

    return DownloadOptions(
        url=url,
        input_file=input_file,
        profile=profile,
        destination=destination,
        archive=archive,
        sleep_request_s=sleep_request_s,
        cookies_file=cookies_file,
        cookies_from_browser=cookies_from_browser,
    )


def build_command(options: DownloadOptions) -> list[str]:
    """Turn validated options into the gallery-dl command line."""
    return build_gallerydl_command(
        destination=options.destination,
        archive_file=options.archive,
        sleep_request_s=options.sleep_request_s,
        url=options.url,
        input_file=options.input_file,
        profile=options.profile,
        cookies_file=options.cookies_file,
        cookies_from_browser=options.cookies_from_browser,
    )


def main(
    argv: Sequence[str] | None = None,
    *,
    settings: Any | None = None,
    runner: Runner | None = None,
) -> int:
    """Run the gallery-dl download CLI; returns 0, 1 (runtime), or 2 (input)."""
    parser = build_parser()
    try:
        args = parser.parse_args(list(argv) if argv is not None else None)
    except SystemExit as error:
        if error.code is None:
            return 0
        return error.code if isinstance(error.code, int) else 2

    try:
        loaded = settings if settings is not None else load_config(args.config)
    except ConfigError:
        print(
            "error: could not load config.yaml for download defaults; "
            "check the local configuration",
            file=sys.stderr,
        )
        return 2

    try:
        options = resolve_download_options(loaded, args)
        command = build_command(options)
    except CliInputError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    except ValueError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2

    try:
        options.destination.mkdir(parents=True, exist_ok=True)
        options.archive.parent.mkdir(parents=True, exist_ok=True)
        run_gallerydl_command(command, runner=runner)
    except DownloadError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    except OSError as error:
        print(
            f"error: could not prepare download directories ({type(error).__name__})",
            file=sys.stderr,
        )
        return 1
    return 0
