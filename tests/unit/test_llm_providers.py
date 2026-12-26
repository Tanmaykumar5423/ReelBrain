from __future__ import annotations

import json

import httpx
import pytest
from openai import AsyncOpenAI

from reelbrain.llm.providers import (
    AuthOrBilling,
    LLMProviderClient,
    RateLimited,
    TooLong,
    Transient,
    UnsupportedMode,
)


class FakeCompletions:
    def __init__(self, response=None, error=None) -> None:
        self.response = response
        self.errors = error if isinstance(error, list) else [error]
        self.calls: list[dict] = []

    async def create(self, **kwargs):
        self.calls.append(kwargs)
        if self.errors and self.errors[0]:
            raise self.errors.pop(0)
        return self.response


class FakeClient:
    def __init__(self, completions) -> None:
        self.chat = type("Chat", (), {"completions": completions})()


def response(text="{}", prompt=4, completion=5):
    message = type("Msg", (), {"content": text})()
    choice = type("Choice", (), {"message": message})()
    return type(
        "Response",
        (),
        {
            "choices": [choice],
            "usage": type(
                "Usage",
                (),
                {"prompt_tokens": prompt, "completion_tokens": completion},
            )(),
        },
    )()


@pytest.mark.asyncio
async def test_success_returns_text_and_token_counts() -> None:
    client = FakeCompletions(response('{"ok":true}'))
    result = await LLMProviderClient(
        "groq", "model", client=FakeClient(client)
    ).complete(
        "system", "user", json_mode="json_object", max_tokens=20, temperature=0.2
    )
    assert result.text == '{"ok":true}'
    assert result.prompt_tokens == 4
    assert result.completion_tokens == 5
    assert client.calls[0]["response_format"] == {"type": "json_object"}


@pytest.mark.asyncio
async def test_extra_body_and_fallback_models_are_not_top_level_kwargs() -> None:
    completions = FakeCompletions(response=response('{"ok":true}'))
    extra = {"reasoning": {"enabled": False}}
    fallbacks = ["fallback/model:free"]
    result = await LLMProviderClient(
        "openrouter",
        "primary/model:free",
        client=FakeClient(completions),
        fallback_models=fallbacks,
        extra_body=extra,
    ).complete("s", "u", json_mode="json_object", max_tokens=20, temperature=0.2)
    assert result.provider == "openrouter"
    call = completions.calls[0]
    assert "models" not in call
    assert call["extra_body"] == {
        "reasoning": {"enabled": False},
        "models": ["fallback/model:free"],
    }
    assert extra == {"reasoning": {"enabled": False}}
    assert fallbacks == ["fallback/model:free"]


@pytest.mark.asyncio
async def test_no_extra_body_when_provider_has_no_overrides() -> None:
    completions = FakeCompletions(response=response('{"ok":true}'))
    await LLMProviderClient("groq", "m", client=FakeClient(completions)).complete(
        "s", "u", json_mode="json_object", max_tokens=20, temperature=0.2
    )
    assert "extra_body" not in completions.calls[0]


@pytest.mark.asyncio
async def test_real_sdk_serializes_extra_body_fields_in_request_json() -> None:
    captured: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(json.loads(request.content))
        return httpx.Response(
            200,
            json={
                "id": "chatcmpl-test",
                "object": "chat.completion",
                "created": 1,
                "model": "primary/model:free",
                "choices": [
                    {
                        "index": 0,
                        "message": {
                            "role": "assistant",
                            "content": '{"ok":true}',
                        },
                        "finish_reason": "stop",
                    }
                ],
                "usage": {
                    "prompt_tokens": 1,
                    "completion_tokens": 2,
                    "total_tokens": 3,
                },
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http_client:
        sdk = AsyncOpenAI(
            api_key="test-key",
            base_url="https://example.test/v1",
            http_client=http_client,
        )
        result = await LLMProviderClient(
            "openrouter",
            "primary/model:free",
            client=sdk,
            fallback_models=["fallback/model:free"],
            extra_body={"reasoning": {"enabled": False}},
        ).complete("s", "u", json_mode="json_object", max_tokens=20, temperature=0.2)

    assert result.text == '{"ok":true}'
    assert captured[0]["model"] == "primary/model:free"
    assert captured[0]["models"] == ["fallback/model:free"]
    assert captured[0]["reasoning"] == {"enabled": False}


@pytest.mark.asyncio
async def test_status_and_transport_errors_are_classified() -> None:
    for status, expected in [
        (401, AuthOrBilling),
        (402, AuthOrBilling),
        (403, AuthOrBilling),
        (500, Transient),
    ]:
        error = type("Error", (Exception,), {"status_code": status, "response": None})()
        completions = FakeCompletions(error=error)
        with pytest.raises(expected):
            await LLMProviderClient("x", "m", client=FakeClient(completions)).complete(
                "s", "u", json_mode="none", max_tokens=1, temperature=0
            )


@pytest.mark.asyncio
async def test_rate_limit_retry_after_defaults_and_headers() -> None:
    for error, expected in [
        (type("Error", (Exception,), {"status_code": 429, "response": None})(), 60),
        (
            type(
                "Error",
                (Exception,),
                {
                    "status_code": 429,
                    "response": type(
                        "Response", (), {"headers": {"Retry-After": "30"}}
                    )(),
                },
            )(),
            30,
        ),
    ]:
        with pytest.raises(RateLimited) as raised:
            await LLMProviderClient(
                "x", "m", client=FakeClient(FakeCompletions(error=error))
            ).complete("s", "u", json_mode="none", max_tokens=1, temperature=0)
        assert raised.value.retry_after == expected


@pytest.mark.asyncio
async def test_response_format_error_retries_without_json_mode() -> None:
    first = type(
        "Error",
        (Exception,),
        {"status_code": 400, "message": "response_format unsupported"},
    )()
    completions = FakeCompletions(response=response("ok"), error=[first, None])
    await LLMProviderClient("x", "m", client=FakeClient(completions)).complete(
        "s", "u", json_mode="json_object", max_tokens=1, temperature=0
    )
    assert len(completions.calls) == 2
    assert "response_format" not in completions.calls[1]


@pytest.mark.asyncio
async def test_context_length_retries_with_halved_inputs() -> None:
    first = type(
        "Error",
        (Exception,),
        {"status_code": 400, "message": "context length exceeded"},
    )()
    completions = FakeCompletions(response=response("ok"), error=[first, None])
    await LLMProviderClient("x", "m", client=FakeClient(completions)).complete(
        "s" * 100, "u" * 100, json_mode="none", max_tokens=1, temperature=0
    )
    assert completions.calls[1]["messages"][0]["content"] == "s" * 50
    assert completions.calls[1]["messages"][1]["content"] == "u" * 50


@pytest.mark.asyncio
async def test_exhausted_special_retries_use_specific_error_classes() -> None:
    for message, expected in [
        ("response_format unsupported", UnsupportedMode),
        ("context length exceeded", TooLong),
    ]:
        error = type("Error", (Exception,), {"status_code": 400, "message": message})()
        completions = FakeCompletions(error=[error, error])
        with pytest.raises(expected):
            await LLMProviderClient("x", "m", client=FakeClient(completions)).complete(
                "s", "u", json_mode="json_object", max_tokens=1, temperature=0
            )
