"""Run a minimal, non-secret smoke test against configured LLM providers."""

from __future__ import annotations

import argparse
import asyncio
import os
import time
from dataclasses import dataclass

import yaml
from dotenv import load_dotenv

from reelbrain.llm.providers import LLMProviderClient
from reelbrain.llm.schema import parse_enrichment


@dataclass(frozen=True)
class SmokeResult:
    provider: str
    valid: bool
    latency_ms: float
    error: str | None = None


async def smoke_provider(
    name: str,
    provider,
    *,
    json_mode: str = "json_object",
    max_tokens: int = 100,
    temperature: float = 0,
) -> SmokeResult:
    started = time.perf_counter()
    try:
        response = await provider.complete(
            "Return a valid ReelBrain enrichment JSON object.",
            "Smoke test: describe a short study tip.",
            json_mode=json_mode,
            max_tokens=max_tokens,
            temperature=temperature,
        )
        parse_enrichment(response.text)
        return SmokeResult(name, True, (time.perf_counter() - started) * 1000)
    except Exception as error:
        return SmokeResult(
            name, False, (time.perf_counter() - started) * 1000, type(error).__name__
        )


async def run(config_path: str | None = None) -> list[SmokeResult]:
    path = config_path or "config.yaml"
    load_dotenv()
    with open(path, encoding="utf-8") as file:
        raw = yaml.safe_load(file)
    llm = raw["llm"]
    results: list[SmokeResult] = []
    order = [name for name in llm["order"] if name != "ollama"] + ["ollama"]
    for name in dict.fromkeys(order):
        provider_config = llm["providers"].get(name)
        if provider_config is None:
            continue
        if str(provider_config["model"]).startswith("<"):
            print(f"{name}: skipped (model placeholder is not configured)")
            continue
        key_env = provider_config.get("key_env")
        if name != "ollama" and not os.getenv(key_env or ""):
            continue
        base_url = provider_config["base_url"]
        if base_url.startswith("${") and base_url.endswith("}"):
            base_url = os.getenv(base_url[2:-1], "http://localhost:11434/v1")
        client = LLMProviderClient(
            name,
            provider_config["model"],
            api_key=os.getenv(key_env or ""),
            base_url=base_url,
            fallback_models=provider_config.get("fallback_models", []),
            extra_body=provider_config.get("extra_body") or {},
        )
        result = await smoke_provider(
            name,
            client,
            json_mode=provider_config.get("json_mode", "none"),
            max_tokens=llm["max_output_tokens"],
            temperature=llm["temperature"],
        )
        results.append(result)
        print(
            f"{result.provider}: {'valid' if result.valid else 'invalid'} "
            f"{result.latency_ms:.0f} ms"
            + (f" ({result.error})" if result.error else "")
        )
    return results


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", default=None)
    args = parser.parse_args()
    results = asyncio.run(run(args.config))
    return 0 if sum(result.valid for result in results) >= 2 else 1


if __name__ == "__main__":
    raise SystemExit(main())
