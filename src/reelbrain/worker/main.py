"""Single-threaded durable worker loop."""

from __future__ import annotations

import logging
import sqlite3
import time
from collections.abc import Callable
from datetime import datetime
from typing import Any

from reelbrain.db.jobs import JobsRepository, utc_now

LOGGER = logging.getLogger(__name__)


class Worker:
    def __init__(
        self,
        connection: sqlite3.Connection,
        *,
        jobs: JobsRepository | None = None,
        pipeline: Callable[[sqlite3.Row], Any] | None = None,
        notify: Callable[[sqlite3.Row, str], None] | None = None,
        clock: Callable[[], datetime] = utc_now,
        poll_interval_s: float = 3,
        max_attempts: int = 6,
        backoff_base_s: int = 120,
        backoff_max_s: int = 21600,
        stale_running_after_s: int = 900,
        import_priority: int = 0,
        import_min_interval_s: float = 20,
        sleeper: Callable[[float], None] = time.sleep,
        heartbeat: Callable[[], Any] | None = None,
        heartbeat_interval_s: float = 60,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self.connection = connection
        self.clock = clock
        self.jobs = jobs or JobsRepository(connection, clock=clock)
        self.pipeline = pipeline or (lambda _job: None)
        self.notify = notify
        self.poll_interval_s = poll_interval_s
        self.max_attempts = max_attempts
        self.backoff_base_s = backoff_base_s
        self.backoff_max_s = backoff_max_s
        self.stale_running_after_s = stale_running_after_s
        self.import_priority = import_priority
        self.import_min_interval_s = import_min_interval_s
        self.sleeper = sleeper
        self.heartbeat = heartbeat
        self.heartbeat_interval_s = heartbeat_interval_s
        self.monotonic = monotonic
        self._last_heartbeat: float | None = None

    def recover_stale(self) -> int:
        return self.jobs.recover_stale(self.stale_running_after_s)

    def maybe_heartbeat(self) -> None:
        if self.heartbeat is None:
            return
        now = self.monotonic()
        if (
            self._last_heartbeat is not None
            and self.heartbeat_interval_s > 0
            and now - self._last_heartbeat < self.heartbeat_interval_s
        ):
            return
        self._last_heartbeat = now
        try:
            self.heartbeat()
        except Exception:
            LOGGER.exception("Worker heartbeat failed")

    def run_once(self) -> bool:
        self.maybe_heartbeat()
        self.recover_stale()
        job = self.jobs.claim()
        if job is None:
            return False
        try:
            self.pipeline(job)
        except Exception as error:
            if job["attempts"] >= self.max_attempts:
                self.jobs.mark_failed(job["id"], str(error))
                self._notify_once(job, str(error))
            else:
                self.jobs.reschedule(
                    job["id"],
                    attempts=job["attempts"],
                    base_seconds=self.backoff_base_s,
                    max_seconds=self.backoff_max_s,
                    error=str(error),
                )
        else:
            self.jobs.mark_done(job["id"])
        if job["priority"] == self.import_priority:
            self.sleeper(self.import_min_interval_s)
        return True

    def run_forever(self) -> None:
        while True:
            if not self.run_once():
                self.sleeper(self.poll_interval_s)

    def _notify_once(self, job: sqlite3.Row, error: str) -> None:
        if not self.notify:
            return
        already_notified = self.connection.execute(
            "SELECT notified FROM jobs WHERE id=?", (job["id"],)
        ).fetchone()["notified"]
        if already_notified:
            return
        self.notify(job, error)
        self.connection.execute(
            "UPDATE jobs SET notified=1 WHERE id=? AND notified=0", (job["id"],)
        )
        self.connection.commit()
