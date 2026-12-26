"""Create ReelBrain's private LightRAG config and optionally install the server."""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

from reelbrain.lightrag.setup_env import (
    DEFAULT_HOST,
    DEFAULT_PORT,
    LightRAGSetupError,
    create_lightrag_environment,
    install_commands,
    load_env_file,
)

ROOT = Path(__file__).resolve().parents[1]


def _run_install(root: Path) -> bool:
    for command in install_commands(root):
        shown = " ".join(command[:4])
        if len(command) > 4:
            shown += " ..."
        print(f"Running: {shown}")
        sys.stdout.flush()
        completed = subprocess.run(command, cwd=root, check=False)
        if completed.returncode != 0:
            print(
                "LightRAG install failed with exit code "
                f"{completed.returncode}. If pip hit a network or build "
                "error, retry the same command.",
                file=sys.stderr,
            )
            return False
    return True


def _account_username(values: dict[str, str]) -> str:
    accounts = values.get("AUTH_ACCOUNTS", "")
    return accounts.split(":", 1)[0].split(",", 1)[0].strip() or "admin"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Write private LightRAG settings to .lightrag/.env without "
            "printing secrets. Pass --install to create .lightrag-venv and "
            "install the LightRAG server there."
        )
    )
    parser.add_argument("--root", type=Path, default=ROOT, help="ReelBrain root")
    parser.add_argument(
        "--force",
        action="store_true",
        help=(
            "Regenerate the env file with new random API key, WebUI login, "
            "and token secret"
        ),
    )
    parser.add_argument(
        "--provider",
        help=(
            "LLM provider name from config.yaml "
            "(default: gemini when usable, else first usable)"
        ),
    )
    parser.add_argument("--model", help="Override the provider's configured model")
    parser.add_argument(
        "--install",
        action="store_true",
        help="Create .lightrag-venv and pip install lightrag-hku[api]==1.5.8",
    )
    args = parser.parse_args(argv)
    root = args.root.resolve()
    try:
        result = create_lightrag_environment(
            root,
            force=args.force,
            llm_provider=args.provider,
            llm_model=args.model,
        )
    except LightRAGSetupError as error:
        print(f"LightRAG setup error: {error}", file=sys.stderr)
        return 1
    if args.install and not _run_install(root):
        return 1

    values = load_env_file(result.env_path)
    host = values.get("HOST", DEFAULT_HOST)
    port = values.get("PORT", str(DEFAULT_PORT))
    host_part = f"[{host}]" if ":" in host else host
    url = f"http://{host_part}:{port}"
    state = "created" if result.created else "existing (use --force to regenerate)"
    print(f"LightRAG env: {result.env_path} [{state}]")
    print(f"Provider: {result.provider or values.get('LLM_BINDING', 'unknown')}")
    print(f"Model: {result.model or values.get('LLM_MODEL', 'unknown')}")
    embedding = (
        f"{values.get('EMBEDDING_BINDING', 'gemini')} / "
        f"{values.get('EMBEDDING_MODEL', 'gemini-embedding-001')}"
    )
    print(f"Embeddings: {embedding}")
    print(f"Server URL: {url}")
    print(
        f"WebUI: {url}/webui (username: {_account_username(values)}; "
        "password is in the env file)"
    )
    print(f"Server installed: {'yes' if result.server_installed else 'no'}")
    if not result.server_installed:
        print("Next: python scripts/lightrag_setup.py --install")
    print("Start server: python scripts/lightrag_server.py")
    print("Sync reels:   python scripts/lightrag_sync.py")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
