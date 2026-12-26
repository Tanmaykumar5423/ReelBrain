from __future__ import annotations

import pytest
from scripts.smoke_providers import smoke_provider


class FakeProvider:
    async def complete(self, *args, **kwargs):
        return type(
            "Result",
            (),
            {
                "text": '{"title":"Smoke"}',
                "prompt_tokens": 1,
                "completion_tokens": 1,
            },
        )()


@pytest.mark.asyncio
async def test_smoke_provider_reports_validity_and_latency() -> None:
    result = await smoke_provider("groq", FakeProvider())
    assert result.valid is True
    assert result.provider == "groq"
    assert result.latency_ms >= 0


@pytest.mark.asyncio
async def test_smoke_provider_reports_invalid_response() -> None:
    class InvalidProvider:
        async def complete(self, *args, **kwargs):
            return type("Result", (), {"text": "not json"})()

    result = await smoke_provider("ollama", InvalidProvider())
    assert result.valid is False
    assert result.error == "ValueError"
