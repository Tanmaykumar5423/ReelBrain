from __future__ import annotations

import sqlite3
from datetime import UTC, datetime, timedelta

import pytest

from reelbrain.llm.providers import RateLimited, Transient
from reelbrain.llm.router import AllProvidersFailed, LLMRouter


class FakeProvider:
    def __init__(self, responses=None, errors=None) -> None:
        self.responses = list(responses or [])
        self.errors = list(errors or [])
        self.calls = 0

    async def complete(self, *args, **kwargs):
        self.calls += 1
        if self.errors:
            raise self.errors.pop(0)
        return self.responses.pop(0)


def result(text: str, provider: str = "fake"):
    return type(
        "Result",
        (),
        {
            "text": text,
            "provider": provider,
            "model": "model",
            "prompt_tokens": 10,
            "completion_tokens": 5,
        },
    )()


def db() -> sqlite3.Connection:
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    connection.execute(
        "CREATE TABLE provider_state("
        "provider TEXT PRIMARY KEY, cooldown_until TEXT, last_error TEXT)"
    )
    connection.execute(
        "CREATE TABLE provider_usage("
        "provider TEXT, day TEXT, requests INTEGER NOT NULL DEFAULT 0, "
        "tokens INTEGER NOT NULL DEFAULT 0, "
        "attempts INTEGER NOT NULL DEFAULT 0, "
        "rate_limits INTEGER NOT NULL DEFAULT 0, "
        "PRIMARY KEY(provider, day))"
    )
    return connection


@pytest.mark.asyncio
async def test_success_uses_first_provider_and_skips_rest() -> None:
    first = FakeProvider(responses=[result('{"title":"ok"}', "first")])
    second = FakeProvider(responses=[result('{"title":"bad"}', "second")])
    router = LLMRouter(
        db(),
        [
            ("first", first, {"key": "x", "rpm": 10, "rpd": 10}),
            ("second", second, {"key": "x"}),
        ],
    )
    enrichment, provider = await router.enrich("s", "u", categories=["other"])
    assert enrichment.title == "ok"
    assert provider == "first"
    assert second.calls == 0


@pytest.mark.asyncio
async def test_rate_limit_falls_through_and_persists_cooldown() -> None:
    first = FakeProvider(errors=[RateLimited(30)])
    second = FakeProvider(responses=[result('{"title":"ok"}', "second")])
    connection = db()
    router = LLMRouter(
        connection,
        [("first", first, {"key": "x"}), ("second", second, {"key": "x"})],
    )
    _, provider = await router.enrich("s", "u", categories=["other"])
    assert provider == "second"
    assert router.connection.execute(
        "SELECT cooldown_until FROM provider_state WHERE provider='first'"
    ).fetchone()[0]
    usage = {
        row["provider"]: row
        for row in connection.execute(
            "SELECT provider, requests, attempts, rate_limits FROM provider_usage"
        )
    }
    assert (usage["first"]["attempts"], usage["first"]["rate_limits"]) == (1, 1)
    assert (usage["second"]["requests"], usage["second"]["attempts"]) == (1, 1)


@pytest.mark.asyncio
async def test_invalid_json_gets_one_repair_then_falls_through() -> None:
    first = FakeProvider(
        responses=[result("not json", "first"), result("still bad", "first")]
    )
    second = FakeProvider(responses=[result('{"title":"ok"}', "second")])
    router = LLMRouter(
        db(), [("first", first, {"key": "x"}), ("second", second, {"key": "x"})]
    )
    _, provider = await router.enrich("s", "u", categories=["other"])
    assert provider == "second"
    assert first.calls == 2


@pytest.mark.asyncio
async def test_missing_key_and_local_only() -> None:
    cloud = FakeProvider(responses=[result('{"title":"cloud"}')])
    local = FakeProvider(responses=[result('{"title":"local"}')])
    router = LLMRouter(
        db(),
        [
            ("groq", cloud, {"key": None}),
            ("ollama", local, {"key": None}),
        ],
        local_only=True,
    )
    _, provider = await router.enrich("s", "u", categories=["other"])
    assert provider == "ollama"
    assert cloud.calls == 0


@pytest.mark.asyncio
async def test_all_fail_raises() -> None:
    router = LLMRouter(
        db(),
        [("one", FakeProvider(errors=[RateLimited(10)]), {"key": "x"})],
    )
    with pytest.raises(AllProvidersFailed) as raised:
        await router.enrich("s", "u", categories=["other"])
    assert raised.value.earliest_cooldown is not None


@pytest.mark.asyncio
async def test_empty_key_and_soft_rpm_limit_skip_provider() -> None:
    unavailable = FakeProvider(responses=[result('{"title":"bad"}')])
    limited = FakeProvider(responses=[result('{"title":"bad"}')])
    fallback = FakeProvider(responses=[result('{"title":"ok"}', "fallback")])
    connection = db()
    router = LLMRouter(
        connection,
        [
            ("empty", unavailable, {"key": ""}),
            ("limited", limited, {"rpm": 1}),
            ("fallback", fallback, {"key": "x"}),
        ],
    )
    connection.execute(
        "INSERT INTO provider_usage(provider,day,requests,tokens) "
        "VALUES ('limited', ?, 1, 1)",
        (router.clock().date().isoformat(),),
    )
    connection.commit()
    _, provider = await router.enrich("s", "u", categories=["other"])
    assert provider == "fallback"
    assert unavailable.calls == 0
    assert limited.calls == 0


@pytest.mark.asyncio
async def test_transient_failure_gets_cooldown() -> None:
    failing = FakeProvider(errors=[Transient("down")])
    router = LLMRouter(db(), [("one", failing, {"key": "x"})])
    with pytest.raises(AllProvidersFailed):
        await router.enrich("s", "u", categories=["other"])
    assert router.connection.execute(
        "SELECT cooldown_until FROM provider_state WHERE provider='one'"
    ).fetchone()[0]


@pytest.mark.asyncio
async def test_import_batch_rate_limit_throttle_under_10_percent() -> None:
    # 20 items imported in sequence with 20s interval (import_min_interval_s = 20)
    # Primary hits 429 on item 3, cooldown kicks in, router falls through to secondary
    current_time = datetime(2026, 11, 1, 10, 0, 0, tzinfo=UTC)

    primary_responses = [
        result('{"title":"ok1"}', "primary"),
        result('{"title":"ok2"}', "primary"),
    ]
    # Primary errors on 3rd call with 60s cooldown
    primary = FakeProvider(
        responses=primary_responses
        + [result(f'{{"title":"ok{i}"}}', "primary") for i in range(10, 21)],
        errors=[RateLimited(60)],
    )
    secondary_responses = [
        result(f'{{"title":"ok{i}"}}', "secondary") for i in range(3, 21)
    ]
    secondary = FakeProvider(responses=secondary_responses)

    router = LLMRouter(
        db(),
        [
            ("primary", primary, {"key": "p-key", "rpm": 24}),
            ("secondary", secondary, {"key": "s-key", "rpm": 8}),
        ],
        clock=lambda: current_time,
    )

    rate_limit_failures = 0
    total_calls = 20

    for i in range(total_calls):
        current_time += timedelta(seconds=20)
        try:
            _, chosen = await router.enrich("sys", f"user {i}", categories=["other"])
            assert chosen in ("primary", "secondary")
        except AllProvidersFailed:
            rate_limit_failures += 1

    # Acceptance criterion: fewer than 10% of LLM calls hit an unhandled rate limit
    failure_rate = rate_limit_failures / total_calls
    assert failure_rate < 0.10
    assert failure_rate == 0.0
