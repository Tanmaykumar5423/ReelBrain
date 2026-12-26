"""Supervise the bot and worker as independent child processes."""

from __future__ import annotations

import os
import subprocess
import sys
import time
from collections.abc import Callable, Sequence
from typing import Any


def _creation_options() -> dict[str, Any]:
    if os.name == "nt":
        return {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
    return {"start_new_session": True}


def _stop(process: Any, *, timeout: float = 5) -> None:
    if process.poll() is not None:
        return
    if os.name == "nt":
        try:
            process.send_signal(subprocess.signal.CTRL_BREAK_EVENT)
            process.wait(timeout=timeout)
            return
        except (OSError, subprocess.TimeoutExpired):
            pass
    process.terminate()
    try:
        process.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=timeout)


def supervise(
    commands: Sequence[Sequence[str]],
    *,
    popen: Callable[..., Any] = subprocess.Popen,
    sleep: Callable[[float], None] = time.sleep,
    poll_interval: float = 0.25,
    max_backoff: float = 30,
) -> None:
    """Keep each command running, independently restarting exited children."""
    children: list[dict[str, Any]] = []
    for command in commands:
        children.append(
            {
                "command": list(command),
                "process": popen(list(command), **_creation_options()),
                "failures": 0,
                "restart_at": None,
            }
        )
    try:
        while True:
            now = time.monotonic()
            for child in children:
                process = child["process"]
                if process.poll() is None:
                    continue
                if child["restart_at"] is None:
                    child["failures"] += 1
                    delay = min(2 ** (child["failures"] - 1), max_backoff)
                    child["restart_at"] = now + delay
                elif now >= child["restart_at"]:
                    child["process"] = popen(child["command"], **_creation_options())
                    child["restart_at"] = None
            sleep(poll_interval)
    except KeyboardInterrupt:
        pass
    finally:
        for child in children:
            _stop(child["process"])


def run() -> None:
    """Start the bot and processing worker under one Windows-safe supervisor."""
    command = [sys.executable, "-m", "reelbrain"]
    supervise([[*command, "bot"], [*command, "worker"]])
