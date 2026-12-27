"""Worker heartbeat recording and stale-worker alerting."""

from __future__ import annotations

import json
import os
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime

from reelbrain.db.kv import KVRepository

WORKER_HEARTBEAT_KEY = "worker:heartbeat"
WORKER_HEARTBEAT_ALERT_KEY = "worker:heartbeat:alerted"
DEFAULT_HEARTBEAT_ALERT_AFTER_S = 300


@dataclass(frozen=True)
class HeartbeatStatus:
    present: bool
    last_at: str | None
    age_s: float | None
    stale: bool
    pid: int | None = None


def _utc(moment: datetime | None) -> datetime:
    value = moment or datetime.now(UTC)
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _iso(moment: datetime) -> str:
    return _utc(moment).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _parse(value: object) -> datetime | None:
    if not value:
        return None
    text = str(value).strip()
    try:
        return _utc(datetime.fromisoformat(text.replace("Z", "+00:00")))
    except ValueError:
        return None


def record_heartbeat(
    connection: sqlite3.Connection,
    *,
    now: datetime | None = None,
    pid: int | None = None,
) -> dict[str, object]:
    """Store the worker's latest heartbeat in the SQLite KV table."""
    payload: dict[str, object] = {
        "at": _iso(now or datetime.now(UTC)),
        "pid": int(pid if pid is not None else os.getpid()),
    }
    KVRepository(connection).set(
        WORKER_HEARTBEAT_KEY,
        json.dumps(payload, ensure_ascii=False, sort_keys=True),
    )
    return payload


def read_heartbeat(connection: sqlite3.Connection) -> dict[str, object] | None:
    raw = KVRepository(connection).get(WORKER_HEARTBEAT_KEY)
    if not raw:
        return None
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        return None
    if not isinstance(payload, dict) or not isinstance(payload.get("at"), str):
        return None
    return payload


def heartbeat_status(
    connection: sqlite3.Connection,
    *,
    now: datetime | None = None,
    alert_after_s: float = DEFAULT_HEARTBEAT_ALERT_AFTER_S,
) -> HeartbeatStatus:
    """Return the worker heartbeat state relative to ``now``."""
    payload = read_heartbeat(connection)
    moment = _utc(now)
    if payload is None:
        return HeartbeatStatus(False, None, None, True)
    raw_at = str(payload.get("at"))
    parsed = _parse(raw_at)
    age = max(0.0, (moment - parsed).total_seconds()) if parsed is not None else None
    stale = age is None or age > alert_after_s
    pid_value = payload.get("pid")
    pid = int(pid_value) if isinstance(pid_value, int | float) else None
    return HeartbeatStatus(True, raw_at, age, stale, pid)


def _age_text(age_s: float | None) -> str:
    if age_s is None:
        return "unknown"
    seconds = int(max(0.0, age_s))
    if seconds < 60:
        return f"{seconds}s"
    minutes = seconds // 60
    if minutes < 60:
        return f"{minutes}m"
    hours = minutes // 60
    return f"{hours}h"


def format_heartbeat_status(status: HeartbeatStatus) -> str:
    if not status.present:
        return "Worker heartbeat: no heartbeat yet"
    age = _age_text(status.age_s)
    if status.stale:
        return f"Worker heartbeat: offline (last heartbeat {age} ago)"
    return f"Worker heartbeat: online ({age} ago)"


def _clear_alert_marker(connection: sqlite3.Connection) -> None:
    connection.execute("DELETE FROM kv WHERE key = ?", (WORKER_HEARTBEAT_ALERT_KEY,))
    connection.commit()


def heartbeat_alert_if_needed(
    connection: sqlite3.Connection,
    *,
    now: datetime | None = None,
    alert_after_s: float = DEFAULT_HEARTBEAT_ALERT_AFTER_S,
) -> str | None:
    """Return one alert message per missing/stale heartbeat episode."""
    status = heartbeat_status(connection, now=now, alert_after_s=alert_after_s)
    if status.present and not status.stale:
        _clear_alert_marker(connection)
        return None
    fingerprint = status.last_at or "missing"
    repository = KVRepository(connection)
    if repository.get(WORKER_HEARTBEAT_ALERT_KEY) == fingerprint:
        return None
    repository.set(WORKER_HEARTBEAT_ALERT_KEY, fingerprint)
    if not status.present:
        return (
            "<b>Worker heartbeat missing</b>\n"
            "The ReelBrain worker has not reported a heartbeat yet. "
            "Start it or check Windows Task Scheduler."
        )
    minutes = max(1, int(round((status.age_s or 0) / 60)))
    return (
        "<b>Worker heartbeat stale</b>\n"
        f"No heartbeat from the ReelBrain worker for {minutes} min "
        f"(last {status.last_at}). Check the worker process or "
        "Windows Task Scheduler."
    )
