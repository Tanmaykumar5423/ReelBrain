"""Command-line entry point for ReelBrain."""

import argparse
import sys
from pathlib import Path

from reelbrain.config import load_config
from reelbrain.db.connection import connect
from reelbrain.importer import import_path


def main(argv: list[str] | None = None) -> int:
    """Run the ReelBrain command-line interface."""
    arguments = list(sys.argv[1:] if argv is None else argv)
    if arguments[:1] == ["download"]:
        from reelbrain.download_cli import main as download_main

        return download_main(arguments[1:])
    if arguments[:1] == ["facebook-reels"]:
        from reelbrain.facebook_cli import main as facebook_main

        return facebook_main(arguments[1:])
    parser = argparse.ArgumentParser(prog="reelbrain")
    commands = parser.add_subparsers(dest="command", required=True)
    importer = commands.add_parser("import")
    importer.add_argument("path", type=Path)
    commands.add_parser("run")
    commands.add_parser("bot")
    commands.add_parser("worker")
    commands.add_parser(
        "download",
        add_help=False,
        help="Download media with gallery-dl (single URL, batch file, or profile)",
    )
    commands.add_parser(
        "facebook-reels",
        add_help=False,
        help=(
            "Collect Facebook profile/page Reel URLs with Chrome (optional Selenium)"
        ),
    )
    args = parser.parse_args(arguments)
    if args.command == "import":
        settings = load_config()
        connection = connect(settings.app.data_dir / "reelbrain.db")
        print(import_path(args.path, connection).message)
    elif args.command == "run":
        from reelbrain.launcher import run

        run()
    elif args.command == "bot":
        from reelbrain.runtime import run_bot

        run_bot()
    elif args.command == "worker":
        from reelbrain.runtime import run_worker

        run_worker()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
