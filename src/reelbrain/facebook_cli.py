"""CLI for collecting Facebook profile/channel Reels with Chrome and Selenium."""

from __future__ import annotations

import argparse
import csv
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from reelbrain.config import ConfigError, load_config
from reelbrain.db.connection import connect
from reelbrain.facebook_sync import (
    DEFAULT_MAX_SCROLLS,
    DEFAULT_SCROLL_PAUSE_S,
    FacebookSyncError,
    create_chrome_driver,
    looks_shell_truncated,
    normalize_channel_url,
    scrape_reel_urls,
)
from reelbrain.importer import import_reels

DriverFactory = Callable[[Path], Any]
InputFunc = Callable[[str], str]


def _non_empty_path(raw: str) -> Path:
    text = str(raw).strip()
    if not text:
        raise argparse.ArgumentTypeError("path must not be empty")
    return Path(text)


def _positive_int(raw: str) -> int:
    try:
        value = int(raw)
    except ValueError as error:
        raise argparse.ArgumentTypeError("must be a positive integer") from error
    if value <= 0:
        raise argparse.ArgumentTypeError("must be a positive integer")
    return value


def _positive_float(raw: str) -> float:
    try:
        value = float(raw)
    except ValueError as error:
        raise argparse.ArgumentTypeError("must be a positive number") from error
    if value <= 0:
        raise argparse.ArgumentTypeError("must be a positive number")
    return value


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="reelbrain facebook-reels",
        description=(
            "Open a Facebook profile or page Reels tab in Chrome, scroll to "
            "collect Reel URLs, then print them, save a CSV, and/or queue them "
            "for the ReelBrain worker. Log in manually when the Chrome window "
            "opens; the persistent profile keeps the login for later runs."
        ),
    )
    parser.add_argument(
        "url",
        help="Facebook profile, page, or Reels tab URL (quote URLs containing '&')",
    )
    parser.add_argument(
        "--import",
        dest="enqueue",
        action="store_true",
        help="Queue collected reels in ReelBrain's database for the worker",
    )
    parser.add_argument(
        "--csv",
        type=_non_empty_path,
        help="Write collected Reel URLs to a CSV file (one URL per row)",
    )
    parser.add_argument(
        "--limit",
        type=_positive_int,
        help="Stop after collecting this many reels",
    )
    parser.add_argument(
        "--profile-dir",
        type=_non_empty_path,
        help=(
            "Persistent Chrome profile directory "
            "(default: <data_dir>/facebook-chrome-profile)"
        ),
    )
    parser.add_argument(
        "--scroll-pause",
        type=_positive_float,
        help=f"Seconds to wait after each scroll (default: {DEFAULT_SCROLL_PAUSE_S})",
    )
    parser.add_argument(
        "--max-scrolls",
        type=_positive_int,
        help=f"Maximum scroll steps (default: {DEFAULT_MAX_SCROLLS})",
    )
    parser.add_argument(
        "--no-wait",
        action="store_true",
        help="Skip the manual login pause (use a saved Chrome login)",
    )
    parser.add_argument(
        "--config",
        type=_non_empty_path,
        default=Path("config.yaml"),
        help="config.yaml used for the data directory (default: ./config.yaml)",
    )
    return parser


def _profile_dir(args: argparse.Namespace, settings: Any) -> Path:
    if args.profile_dir is not None:
        return Path(args.profile_dir)
    app = getattr(settings, "app", None)
    data_dir = getattr(app, "data_dir", None) or Path("./data")
    return Path(data_dir) / "facebook-chrome-profile"


def main(
    argv: Sequence[str] | None = None,
    *,
    settings: Any | None = None,
    driver_factory: DriverFactory | None = None,
    input_func: InputFunc | None = None,
) -> int:
    """Collect Facebook Reel URLs; returns 0, 1 (runtime), or 2 (input)."""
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
            "error: could not load config.yaml for the data directory; "
            "check the local configuration",
            file=sys.stderr,
        )
        return 2

    if looks_shell_truncated(args.url):
        print(
            "warning: the URL looks truncated after the profile id; adding the "
            "Reels tab automatically. Quote URLs containing '&'.",
            file=sys.stderr,
        )
    try:
        channel_url = normalize_channel_url(args.url)
    except ValueError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2

    factory = driver_factory or create_chrome_driver
    try:
        driver = factory(_profile_dir(args, loaded))
    except FacebookSyncError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    except OSError as error:
        print(
            f"error: could not prepare the Chrome profile ({type(error).__name__})",
            file=sys.stderr,
        )
        return 1
    except Exception as error:
        print(
            f"error: could not start Chrome ({type(error).__name__})",
            file=sys.stderr,
        )
        return 1

    wait_for_ready: Callable[[], None] | None = None
    if not args.no_wait:
        prompt_input = input_func or input

        def wait_for_ready() -> None:
            print(
                "If you are not logged in, log in to Facebook in the opened "
                "Chrome window so all reels are visible."
            )
            print(
                "When the page is ready, return here and press Enter to start "
                "scrolling."
            )
            try:
                prompt_input("Press Enter to start scrolling and collecting reels... ")
            except EOFError:
                print(
                    "warning: no terminal input available; continuing without waiting.",
                    file=sys.stderr,
                )

    try:
        reels = scrape_reel_urls(
            driver,
            channel_url,
            limit=args.limit,
            max_scrolls=(
                args.max_scrolls
                if args.max_scrolls is not None
                else DEFAULT_MAX_SCROLLS
            ),
            scroll_pause_s=(
                args.scroll_pause
                if args.scroll_pause is not None
                else DEFAULT_SCROLL_PAUSE_S
            ),
            wait_for_ready=wait_for_ready,
        )
    except KeyboardInterrupt:
        print("Cancelled.", file=sys.stderr)
        return 130
    except (FacebookSyncError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    except Exception as error:
        print(
            f"error: Facebook scraping failed ({type(error).__name__})",
            file=sys.stderr,
        )
        return 1
    finally:
        try:
            driver.quit()
        except Exception:
            pass

    if not reels:
        print(
            "No Facebook reels found on that page. Check the URL, log in in "
            "Chrome, or retry without --no-wait.",
            file=sys.stderr,
        )
        return 1

    csv_path = Path(args.csv) if args.csv is not None else None
    if csv_path is not None:
        try:
            csv_path.parent.mkdir(parents=True, exist_ok=True)
            with csv_path.open("w", newline="", encoding="utf-8") as handle:
                writer = csv.writer(handle)
                for reel in reels:
                    writer.writerow([reel.canonical])
        except OSError as error:
            print(
                f"error: could not write CSV ({type(error).__name__})",
                file=sys.stderr,
            )
            return 1
        print(f"Saved {len(reels)} reel URL(s) to {csv_path}")

    if args.enqueue:
        app = getattr(loaded, "app", None)
        data_dir = Path(getattr(app, "data_dir", "./data"))
        try:
            connection = connect(data_dir / "reelbrain.db")
        except Exception as error:
            print(
                f"error: could not open ReelBrain database ({type(error).__name__})",
                file=sys.stderr,
            )
            return 1
        try:
            result = import_reels(reels, connection)
        except Exception as error:
            print(
                f"error: could not queue reels ({type(error).__name__})",
                file=sys.stderr,
            )
            return 1
        finally:
            connection.close()
        print(result.message)

    if csv_path is None and not args.enqueue:
        for reel in reels:
            print(reel.canonical)
    return 0
