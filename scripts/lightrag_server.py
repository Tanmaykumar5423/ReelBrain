"""Launch the isolated LightRAG server for ReelBrain."""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

from reelbrain.lightrag.setup_env import (
    LightRAGSetupError,
    build_server_launch,
    load_env_file,
)

ROOT = Path(__file__).resolve().parents[1]


def _stop_process(process: subprocess.Popen[bytes]) -> None:
    if process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=10)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Start the LightRAG server from .lightrag-venv using settings in "
            ".lightrag/.env. Binds to loopback only."
        )
    )
    parser.add_argument("--root", type=Path, default=ROOT, help="ReelBrain root")
    parser.add_argument(
        "--check",
        action="store_true",
        help="Validate the env file and installation, print connection info, and exit",
    )
    args = parser.parse_args(argv)
    root = args.root.resolve()
    try:
        launch = build_server_launch(root)
    except LightRAGSetupError as error:
        print(f"LightRAG server error: {error}", file=sys.stderr)
        return 1

    values = load_env_file(launch.env_file)
    accounts = values.get("AUTH_ACCOUNTS", "")
    username = accounts.split(":", 1)[0].split(",", 1)[0].strip() or launch.username
    print(f"LightRAG server: {launch.url}")
    print(f"WebUI: {launch.url}/webui (username: {username})")
    print(f"API docs: {launch.url}/docs")
    print(f"Config: {launch.env_file}")
    if args.check:
        print("Launch check passed (server not started).")
        return 0

    print("Press Ctrl+C to stop.")
    sys.stdout.flush()
    try:
        process = subprocess.Popen(launch.command, cwd=launch.cwd, env=launch.env)
    except OSError as error:
        print(f"Could not start LightRAG server: {error}", file=sys.stderr)
        return 1
    try:
        return process.wait()
    except KeyboardInterrupt:
        print("Stopping LightRAG server...")
        _stop_process(process)
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
