"""Sync ReelBrain reels from SQLite into a running LightRAG server."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from reelbrain.lightrag.setup_env import (
    DEFAULT_HOST,
    DEFAULT_PORT,
    LIGHTRAG_DIR,
    LIGHTRAG_ENV_NAME,
    load_env_file,
)
from reelbrain.lightrag.sync import (
    DEFAULT_POLL_INTERVAL_S,
    DEFAULT_TIMEOUT_S,
    LightRAGClient,
    LightRAGSyncError,
    SyncResult,
    sync_documents,
)

ROOT = Path(__file__).resolve().parents[1]


def _resolve_api_key(env_file: Path, name: str) -> str:
    values = load_env_file(env_file) if env_file.exists() else {}
    return (values.get(name) or os.environ.get(name, "")).strip()


def _resolve_base_url(env_file: Path, override: str | None) -> str:
    if override:
        return override.rstrip("/")
    env_url = os.environ.get("LIGHTRAG_BASE_URL", "").strip()
    if env_url:
        return env_url.rstrip("/")
    values = load_env_file(env_file) if env_file.exists() else {}
    host = values.get("HOST", DEFAULT_HOST)
    port = values.get("PORT", str(DEFAULT_PORT))
    if host in ("0.0.0.0", "::"):
        host = "127.0.0.1"
    host_part = f"[{host}]" if ":" in host else host
    return f"http://{host_part}:{port}"


def _print_result(result: SyncResult) -> None:
    label = result.action.replace("_", " ")
    line = f"reel {result.reel_id}: {label} ({result.file_source})"
    if result.doc_id:
        line += f" doc={result.doc_id}"
    print(line, flush=True)


def _summary(results: list[SyncResult], *, dry_run: bool) -> str:
    counts: dict[str, int] = {}
    for result in results:
        counts[result.action] = counts.get(result.action, 0) + 1
    parts = [f"{count}={counts[count]}" for count in sorted(counts)]
    prefix = "Dry run (server not contacted)" if dry_run else "Synced"
    detail = ", ".join(parts) if parts else "no indexable reels"
    return f"{prefix}: {len(results)} reels ({detail})"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Incrementally sync ReelBrain reels from SQLite into LightRAG via "
            "its REST API. Secrets are read from .lightrag/.env and "
            "never printed."
        )
    )
    parser.add_argument(
        "--db",
        type=Path,
        default=ROOT / "data" / "reelbrain.db",
        help="ReelBrain SQLite database",
    )
    parser.add_argument(
        "--state",
        type=Path,
        default=ROOT / LIGHTRAG_DIR / "sync_state.json",
        help="Incremental sync state file",
    )
    parser.add_argument(
        "--env-file",
        type=Path,
        default=ROOT / LIGHTRAG_DIR / LIGHTRAG_ENV_NAME,
        help="Private LightRAG env file with the API key",
    )
    parser.add_argument(
        "--base-url", help="LightRAG server URL (default from env file)"
    )
    parser.add_argument(
        "--api-key-env",
        default="LIGHTRAG_API_KEY",
        help="Env variable name holding the LightRAG API key",
    )
    parser.add_argument(
        "--reel-id",
        type=int,
        action="append",
        help="Only sync this reel id (repeatable)",
    )
    parser.add_argument("--limit", type=int, help="Maximum number of indexable reels")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print the plan without contacting LightRAG",
    )
    parser.add_argument(
        "--full",
        action="store_true",
        help="Re-sync even when the content hash is unchanged",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=DEFAULT_TIMEOUT_S,
        help="Seconds to wait for each insert/delete",
    )
    parser.add_argument(
        "--poll-interval",
        type=float,
        default=DEFAULT_POLL_INTERVAL_S,
        help="Seconds between status polls",
    )
    args = parser.parse_args(argv)

    client: LightRAGClient | None = None
    if not args.dry_run:
        api_key = _resolve_api_key(args.env_file, args.api_key_env)
        if not api_key:
            print(
                f"LightRAG API key not found in {args.env_file} ({args.api_key_env}). "
                "Run: python scripts/lightrag_setup.py",
                file=sys.stderr,
            )
            return 1
        base_url = _resolve_base_url(args.env_file, args.base_url)
        client = LightRAGClient(base_url, api_key, timeout_s=60.0)

    try:
        results = sync_documents(
            args.db,
            args.state,
            client,
            reel_ids=args.reel_id,
            limit=args.limit,
            full=args.full,
            timeout_s=args.timeout,
            poll_interval_s=args.poll_interval,
            on_result=_print_result,
        )
    except LightRAGSyncError as error:
        print(f"LightRAG sync error: {error}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("LightRAG sync interrupted.", file=sys.stderr)
        return 130
    print(_summary(results, dry_run=args.dry_run))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
