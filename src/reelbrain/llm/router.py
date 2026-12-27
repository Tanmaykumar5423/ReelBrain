"""Ordered, quota-aware LLM provider routing."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from typing import Any

from .postprocess import ProcessedEnrichment, postprocess
from .providers import AuthOrBilling, RateLimited, Transient
from .schema import parse_enrichment


class AllProvidersFailed(RuntimeError):
    """No configured provider could complete the request."""

    def __init__(self, message: str, earliest_cooldown: datetime | None = None):
        super().__init__(message)
        self.earliest_cooldown = earliest_cooldown


def _now() -> datetime:
    return datetime.now(UTC)


def _iso(value: datetime) -> str:
    return value.astimezone(UTC).isoformat()


class LLMRouter:
    def __init__(
        self,
        connection: sqlite3.Connection,
        providers: Iterable[tuple[str, Any, dict[str, Any]]],
        *,
        local_only: bool = False,
        clock=_now,
        max_retries_per_job: int = 8,
        optional_ollama: tuple[Any, dict[str, Any]] | None = None,
    ) -> None:
        self.connection = connection
        self.providers = list(providers)
        if optional_ollama is not None and not any(
            name == "ollama" for name, _, _ in self.providers
        ):
            self.providers.append(("ollama", *optional_ollama))
        self.local_only = local_only
        self.clock = clock
        self.max_retries_per_job = max_retries_per_job
        self._events: dict[str, list[tuple[datetime, int]]] = {}

    async def enrich(
        self,
        system: str,
        user: str,
        *,
        categories: list[str],
        today=None,
        upload_date=None,
        caption: str = "",
    ) -> tuple[ProcessedEnrichment, str]:
        failures: list[str] = []
        calls = 0
        for name, provider, config in self.providers:
            if calls >= self.max_retries_per_job:
                break
            if self.local_only and name != "ollama":
                continue
            if name != "ollama" and not str(config.get("key") or "").strip():
                continue
            if self._in_cooldown(name) or self._soft_limit_reached(name, config):
                continue
            try:
                if calls >= self.max_retries_per_job:
                    break
                calls += 1
                self._record_attempt(name)
                result = await provider.complete(
                    system,
                    user,
                    json_mode=config.get("json_mode", "json_object"),
                    max_tokens=config.get("max_tokens", 700),
                    temperature=config.get("temperature", 0.2),
                )
                self._record_usage(name, result, system, user, config)
                try:
                    parsed = parse_enrichment(result.text)
                except Exception as error:
                    if calls >= self.max_retries_per_job:
                        raise
                    calls += 1
                    self._record_attempt(name)
                    result = await provider.complete(
                        system,
                        f"{user}\n\nYour previous reply was not valid JSON: {error}. "
                        "Reply again with ONLY the corrected JSON object.",
                        json_mode="none",
                        max_tokens=config.get("max_tokens", 700),
                        temperature=config.get("temperature", 0.2),
                    )
                    self._record_usage(name, result, system, user, config)
                    parsed = parse_enrichment(result.text)
                return (
                    postprocess(
                        parsed,
                        categories=categories,
                        today=today,
                        caption=caption,
                        upload_date=upload_date,
                    ),
                    name,
                )
            except Exception as error:
                failures.append(f"{name}: {error}")
                if isinstance(error, RateLimited):
                    self._record_rate_limit(name)
                    self._cooldown(name, error.retry_after, str(error))
                elif isinstance(error, AuthOrBilling):
                    self._cooldown(name, 21600, str(error))
                elif isinstance(error, Transient):
                    self._cooldown(name, 60, str(error))
        expiry = self._earliest_cooldown()
        raise AllProvidersFailed("; ".join(failures) or "no provider available", expiry)

    async def answer(
        self,
        system: str,
        user: str,
        *,
        max_tokens: int | None = None,
        temperature: float | None = None,
    ) -> tuple[str, str]:
        """Generate a plain-text answer with the same failover policy as enrich."""
        failures: list[str] = []
        calls = 0
        for name, provider, config in self.providers:
            if calls >= self.max_retries_per_job:
                break
            if self.local_only and name != "ollama":
                continue
            if name != "ollama" and not str(config.get("key") or "").strip():
                continue
            if self._in_cooldown(name) or self._soft_limit_reached(name, config):
                continue
            try:
                calls += 1
                self._record_attempt(name)
                result = await provider.complete(
                    system,
                    user,
                    json_mode="none",
                    max_tokens=max_tokens or config.get("max_tokens", 700),
                    temperature=(
                        config.get("temperature", 0.2)
                        if temperature is None
                        else temperature
                    ),
                )
                self._record_usage(name, result, system, user, config)
                text = str(getattr(result, "text", "") or "").strip()
                if not text:
                    raise ValueError("provider returned an empty answer")
                return text, name
            except Exception as error:
                failures.append(f"{name}: {error}")
                if isinstance(error, RateLimited):
                    self._record_rate_limit(name)
                    self._cooldown(name, error.retry_after, str(error))
                elif isinstance(error, AuthOrBilling):
                    self._cooldown(name, 21600, str(error))
                elif isinstance(error, Transient):
                    self._cooldown(name, 60, str(error))
        expiry = self._earliest_cooldown()
        raise AllProvidersFailed("; ".join(failures) or "no provider available", expiry)

    def _record_attempt(self, name: str) -> None:
        self.connection.execute(
            "INSERT INTO provider_usage(provider,day,attempts) VALUES(?,?,1) "
            "ON CONFLICT(provider,day) DO UPDATE SET attempts=attempts+1",
            (name, self.clock().date().isoformat()),
        )
        self.connection.commit()

    def _record_rate_limit(self, name: str) -> None:
        self.connection.execute(
            "INSERT INTO provider_usage(provider,day,rate_limits) VALUES(?,?,1) "
            "ON CONFLICT(provider,day) DO UPDATE SET rate_limits=rate_limits+1",
            (name, self.clock().date().isoformat()),
        )
        self.connection.commit()

    def _in_cooldown(self, name: str) -> bool:
        row = self.connection.execute(
            "SELECT cooldown_until FROM provider_state WHERE provider=?", (name,)
        ).fetchone()
        return bool(row and row[0] and row[0] > _iso(self.clock()))

    def _cooldown(self, name: str, seconds: int, error: str) -> None:
        until = _iso(self.clock() + timedelta(seconds=seconds))
        self.connection.execute(
            "INSERT INTO provider_state(provider,cooldown_until,last_error) "
            "VALUES(?,?,?) ON CONFLICT(provider) DO UPDATE SET "
            "cooldown_until=excluded.cooldown_until,last_error=excluded.last_error",
            (name, until, error),
        )
        self.connection.commit()

    def _soft_limit_reached(self, name: str, config: dict[str, Any]) -> bool:
        limits = config.get("limits", config)
        now = self.clock()
        events = [
            (timestamp, tokens)
            for timestamp, tokens in self._events.get(name, [])
            if timestamp > now - timedelta(minutes=1)
        ]
        self._events[name] = events
        if limits.get("rpm") and len(events) >= limits["rpm"]:
            return True
        if limits.get("tpm") and sum(item[1] for item in events) >= limits["tpm"]:
            return True
        row = self.connection.execute(
            "SELECT requests, tokens FROM provider_usage WHERE provider=? AND day=?",
            (name, now.date().isoformat()),
        ).fetchone()
        return bool(
            row
            and (
                (limits.get("rpd") and row["requests"] >= limits["rpd"])
                or (limits.get("tpd") and row["tokens"] >= limits["tpd"])
            )
        )

    def _record_usage(
        self,
        name: str,
        result: Any,
        system: str,
        user: str,
        config: dict[str, Any],
    ) -> None:
        tokens = (result.prompt_tokens or 0) + (result.completion_tokens or 0)
        if not tokens:
            tokens = (len(system) + len(user)) // 4 + config.get("max_tokens", 700)
        self._events.setdefault(name, []).append((self.clock(), tokens))
        self.connection.execute(
            "INSERT INTO provider_usage(provider,day,requests,tokens) VALUES(?,?,1,?) "
            "ON CONFLICT(provider,day) DO UPDATE SET "
            "requests=requests+1,tokens=tokens+excluded.tokens",
            (name, self.clock().date().isoformat(), tokens),
        )
        self.connection.commit()

    def _earliest_cooldown(self) -> datetime | None:
        rows = self.connection.execute(
            "SELECT cooldown_until FROM provider_state WHERE cooldown_until IS NOT NULL"
        )
        values = []
        for row in rows:
            try:
                value = datetime.fromisoformat(row[0])
                if value > self.clock():
                    values.append(value)
            except ValueError:
                continue
        return min(values) if values else None
