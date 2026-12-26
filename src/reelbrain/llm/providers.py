"""OpenAI-compatible provider client and error classification."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from openai import AsyncOpenAI


class ProviderError(RuntimeError):
    """Base class for provider failures."""


class RateLimited(ProviderError):
    def __init__(self, retry_after: int = 60) -> None:
        super().__init__(f"rate limited; retry after {retry_after}s")
        self.retry_after = retry_after


class AuthOrBilling(ProviderError):
    pass


class Transient(ProviderError):
    pass


class UnsupportedMode(ProviderError):
    pass


class TooLong(ProviderError):
    pass


@dataclass(frozen=True)
class LLMResult:
    text: str
    prompt_tokens: int | None
    completion_tokens: int | None
    provider: str
    model: str


def _error_message(error: BaseException) -> str:
    return str(getattr(error, "message", error)).lower()


def _retry_after(error: BaseException) -> int:
    response = getattr(error, "response", None)
    headers = getattr(response, "headers", {}) or {}
    try:
        return int(headers.get("Retry-After", 60))
    except (TypeError, ValueError):
        return 60


class LLMProviderClient:
    def __init__(
        self,
        name: str,
        model: str,
        *,
        api_key: str | None = None,
        base_url: str | None = None,
        fallback_models: list[str] | None = None,
        extra_body: dict[str, Any] | None = None,
        client: Any | None = None,
    ) -> None:
        self.name = name
        self.model = model
        self.fallback_models = fallback_models or []
        self.extra_body = dict(extra_body or {})
        self.client = client or AsyncOpenAI(api_key=api_key, base_url=base_url)

    async def complete(
        self,
        system: str,
        user: str,
        *,
        json_mode: str,
        max_tokens: int,
        temperature: float,
    ) -> LLMResult:
        return await self._complete(
            system,
            user,
            json_mode=json_mode,
            max_tokens=max_tokens,
            temperature=temperature,
            retried_mode=False,
            retried_length=False,
        )

    async def _complete(
        self,
        system: str,
        user: str,
        *,
        json_mode: str,
        max_tokens: int,
        temperature: float,
        retried_mode: bool,
        retried_length: bool,
    ) -> LLMResult:
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "max_tokens": max_tokens,
            "temperature": temperature,
        }
        if json_mode != "none":
            payload["response_format"] = {"type": json_mode}
        # Provider-specific body fields (for example reasoning controls) and
        # OpenRouter fallbacks go through extra_body: the OpenAI SDK rejects
        # unknown top-level keyword arguments before sending the request.
        extra_body: dict[str, Any] = dict(self.extra_body)
        if self.fallback_models:
            extra_body["models"] = list(self.fallback_models)
        if extra_body:
            payload["extra_body"] = extra_body
        try:
            response = await self.client.chat.completions.create(**payload)
        except Exception as error:
            status = getattr(error, "status_code", None)
            message = _error_message(error)
            if status == 429:
                raise RateLimited(_retry_after(error)) from error
            if status in {401, 402, 403}:
                raise AuthOrBilling(message) from error
            if (status and status >= 500) or isinstance(
                error, TimeoutError | ConnectionError
            ):
                raise Transient(message) from error
            if "response_format" in message and not retried_mode:
                return await self._complete(
                    system,
                    user,
                    json_mode="none",
                    max_tokens=max_tokens,
                    temperature=temperature,
                    retried_mode=True,
                    retried_length=retried_length,
                )
            if "response_format" in message:
                raise UnsupportedMode(message) from error
            if "context" in message and "length" in message and not retried_length:
                return await self._complete(
                    system[: len(system) // 2],
                    user[: len(user) // 2],
                    json_mode=json_mode,
                    max_tokens=max_tokens,
                    temperature=temperature,
                    retried_mode=retried_mode,
                    retried_length=True,
                )
            if "context" in message and "length" in message:
                raise TooLong(message) from error
            raise Transient(message) from error
        choice = response.choices[0]
        usage = getattr(response, "usage", None)
        return LLMResult(
            text=choice.message.content or "",
            prompt_tokens=getattr(usage, "prompt_tokens", None),
            completion_tokens=getattr(usage, "completion_tokens", None),
            provider=self.name,
            model=self.model,
        )
