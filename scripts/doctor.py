"""Check ReelBrain's host prerequisites without exposing credentials."""

from __future__ import annotations

import ctypes
import importlib.util
import os
import shutil
import sqlite3
import subprocess
import sys
from collections.abc import Mapping
from ctypes import wintypes
from pathlib import Path
from typing import Any

import httpx
import yaml
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = ROOT / "config.yaml"
DATA_DIR = ROOT / "data"


def _placeholder(value: Any) -> bool:
    return isinstance(value, str) and (
        value.strip().startswith("<") and value.strip().endswith(">")
    )


def _print(label: str, state: str, detail: str) -> None:
    print(f"{state:<5} {label}: {detail}")


def _required(label: str, condition: bool, detail: str) -> bool:
    _print(label, "PASS" if condition else "FAIL", detail)
    return condition


def _optional(label: str, condition: bool, detail: str) -> None:
    _print(label, "PASS" if condition else "WARN", detail)


def _tool_version(command: str) -> str | None:
    executable = shutil.which(command)
    if executable is None:
        return None
    try:
        result = subprocess.run(
            [executable, "--version"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    output = (result.stdout or result.stderr).strip().splitlines()
    if not output:
        return None
    return output[0] if output else None


def _sqlite_fts_available() -> bool:
    try:
        with sqlite3.connect(":memory:") as connection:
            connection.execute("CREATE VIRTUAL TABLE probe USING fts5(value)")
        return True
    except sqlite3.Error:
        return False


def _module_installed(module_name: str) -> bool:
    try:
        return importlib.util.find_spec(module_name) is not None
    except (ImportError, ValueError):
        return False


def _sqlite_vec_available() -> bool:
    connection: sqlite3.Connection | None = None
    try:
        from reelbrain.db.connection import _load_sqlite_vec

        connection = sqlite3.connect(":memory:")
        return _load_sqlite_vec(connection)
    except (ImportError, AttributeError, OSError, sqlite3.Error):
        return False
    finally:
        if connection is not None:
            connection.close()


def _writable_data_dir() -> bool:
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        probe = DATA_DIR / ".doctor-write-test"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        return True
    except OSError:
        return False


def _process_memory_mb() -> float | None:
    class ProcessMemoryCounters(ctypes.Structure):
        _fields_ = [
            ("cb", wintypes.DWORD),
            ("page_fault_count", wintypes.DWORD),
            ("peak_working_set_size", ctypes.c_size_t),
            ("working_set_size", ctypes.c_size_t),
            ("quota_peak_paged_pool_usage", ctypes.c_size_t),
            ("quota_paged_pool_usage", ctypes.c_size_t),
            ("quota_peak_non_paged_pool_usage", ctypes.c_size_t),
            ("quota_non_paged_pool_usage", ctypes.c_size_t),
            ("pagefile_usage", ctypes.c_size_t),
            ("peak_pagefile_usage", ctypes.c_size_t),
        ]

    try:
        counters = ProcessMemoryCounters()
        counters.cb = ctypes.sizeof(counters)
        get_memory_info = ctypes.windll.psapi.GetProcessMemoryInfo
        get_memory_info.argtypes = [
            wintypes.HANDLE,
            ctypes.POINTER(ProcessMemoryCounters),
            wintypes.DWORD,
        ]
        get_memory_info.restype = wintypes.BOOL
        success = get_memory_info(
            ctypes.windll.kernel32.GetCurrentProcess(),
            ctypes.byref(counters),
            counters.cb,
        )
        if success:
            return counters.working_set_size / (1024 * 1024)
    except (AttributeError, OSError):
        return None
    return None


def _load_config() -> dict[str, Any]:
    try:
        with CONFIG_PATH.open(encoding="utf-8") as file:
            loaded = yaml.safe_load(file)
    except (OSError, yaml.YAMLError):
        return {}
    return loaded if isinstance(loaded, dict) else {}


def _cloud_provider_key_names(config: dict[str, Any]) -> list[str]:
    """Return key environment names for configured cloud providers, in order."""
    llm = config.get("llm") if isinstance(config, dict) else None
    if not isinstance(llm, dict):
        return []
    providers = llm.get("providers")
    if not isinstance(providers, dict):
        return []
    ordered: list[str] = []
    order = llm.get("order")
    if isinstance(order, list):
        ordered.extend(name for name in order if isinstance(name, str))
    ordered.extend(name for name in providers if name not in ordered)
    key_names: list[str] = []
    for name in ordered:
        if name == "ollama":
            continue
        provider = providers.get(name)
        if not isinstance(provider, dict):
            continue
        key_name = provider.get("key_env")
        base_url = str(provider.get("base_url", ""))
        if (
            isinstance(key_name, str)
            and key_name.strip()
            and not _placeholder(provider.get("model"))
            and not base_url.startswith("${")
            and key_name not in key_names
        ):
            key_names.append(key_name)
    return key_names


def _provider_keys_present(
    config: dict[str, Any], environ: Mapping[str, str]
) -> tuple[bool, list[str]]:
    key_names = _cloud_provider_key_names(config)
    present = any(
        (value := environ.get(name, "").strip()) and not _placeholder(value)
        for name in key_names
    )
    return present, key_names


def _telegram_token_check(token: str) -> tuple[bool, str]:
    try:
        response = httpx.get(
            f"https://api.telegram.org/bot{token}/getMe",
            timeout=10,
        )
    except httpx.HTTPError as error:
        return False, f"request failed ({type(error).__name__})"
    if response.is_success:
        try:
            payload = response.json()
        except ValueError:
            return False, "getMe returned invalid JSON"
        if isinstance(payload, dict) and payload.get("ok") is True:
            return True, "getMe succeeded"
    return False, "getMe rejected the token"


def run_checks() -> int:
    failures = 0
    load_dotenv(ROOT / ".env", override=False)
    config = _load_config()
    _print(
        "Python",
        "PASS" if sys.version_info >= (3, 11) else "FAIL",
        sys.version.split()[0],
    )
    failures += sys.version_info < (3, 11)

    ffmpeg_version = _tool_version("ffmpeg")
    ffmpeg_path = shutil.which("ffmpeg")
    failures += not _required(
        "ffmpeg",
        ffmpeg_version is not None,
        f"{ffmpeg_version} ({ffmpeg_path})"
        if ffmpeg_version and ffmpeg_path
        else "not found on PATH; install ffmpeg and add it to PATH",
    )
    ytdlp_version = _tool_version("yt-dlp")
    failures += not _required(
        "yt-dlp",
        ytdlp_version is not None,
        ytdlp_version or "not found on PATH",
    )
    fts_available = _sqlite_fts_available()
    failures += not _required(
        "SQLite FTS5",
        fts_available,
        f"SQLite {sqlite3.sqlite_version}" if fts_available else "FTS5 unavailable",
    )
    data_writable = _writable_data_dir()
    failures += not _required(
        "Data directory",
        data_writable,
        str(DATA_DIR) if data_writable else f"not writable: {DATA_DIR}",
    )

    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    token_valid, token_detail = (
        _telegram_token_check(token)
        if token
        else (
            False,
            "TELEGRAM_BOT_TOKEN is not set",
        )
    )
    failures += not _required("Telegram token", token_valid, token_detail)
    allowed_user_id = os.getenv("ALLOWED_TELEGRAM_USER_ID", "").strip()
    allowed_user_id_valid = allowed_user_id.isdigit() and int(allowed_user_id) > 0
    failures += not _required(
        "Allowed Telegram user ID",
        allowed_user_id_valid,
        "numeric user ID is configured"
        if allowed_user_id_valid
        else "ALLOWED_TELEGRAM_USER_ID must be a positive numeric ID",
    )

    providers = config.get("llm", {}).get("providers", {})
    configured_provider, provider_key_names = _provider_keys_present(config, os.environ)
    failures += not _required(
        "LLM provider key",
        configured_provider,
        "at least one configured cloud provider key is set"
        if configured_provider
        else "set "
        + (
            ", ".join(provider_key_names)
            if provider_key_names
            else "a cloud provider API key in .env"
        ),
    )

    sqlite_vec_available = _sqlite_vec_available()
    _optional(
        "sqlite-vec",
        sqlite_vec_available,
        "extension loaded"
        if sqlite_vec_available
        else "unavailable; NumPy fallback will be used",
    )
    ollama_url = os.getenv("OLLAMA_BASE_URL", "").strip()
    _optional(
        "Ollama",
        bool(ollama_url),
        "configured" if ollama_url else "not configured",
    )
    try:
        import rapidocr_onnxruntime  # noqa: F401
    except ImportError:
        rapidocr_available = False
    else:
        rapidocr_available = True
    _optional(
        "RapidOCR",
        rapidocr_available,
        "installed" if rapidocr_available else "not installed; OCR is unavailable",
    )
    groq_key = bool(os.getenv("GROQ_API_KEY", "").strip())
    _optional(
        "Groq transcription",
        groq_key,
        "key configured" if groq_key else "key not configured",
    )
    gallerydl_path = shutil.which("gallery-dl")
    _optional(
        "gallery-dl",
        gallerydl_path is not None,
        f"installed ({gallerydl_path})"
        if gallerydl_path
        else "not installed; optional gallery-dl backend and download CLI unavailable",
    )
    instaloader_available = _module_installed("instaloader")
    _optional(
        "instaloader",
        instaloader_available,
        "installed"
        if instaloader_available
        else "not installed; optional automatic download fallback unavailable",
    )
    selenium_available = _module_installed("selenium")
    _optional(
        "selenium",
        selenium_available,
        "installed"
        if selenium_available
        else "not installed; optional facebook-reels profile collector unavailable",
    )

    for provider_name, provider in providers.items():
        model = provider.get("model")
        if _placeholder(model):
            _optional(f"{provider_name} model", False, "config placeholder is unfilled")

    memory = _process_memory_mb()
    _optional(
        "Current process memory",
        memory is not None,
        f"{memory:.1f} MiB working set"
        if memory is not None
        else "unavailable on this platform",
    )
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(run_checks())
