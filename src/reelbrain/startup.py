"""Fast, actionable checks performed before ReelBrain starts its processes."""

from __future__ import annotations

import os
import shutil
from collections.abc import Mapping
from typing import Any


def startup_errors(
    settings: Any,
    *,
    environ: Mapping[str, str] | None = None,
    which=shutil.which,
) -> list[str]:
    """Return one remediation line for each missing runtime prerequisite."""
    env = os.environ if environ is None else environ
    errors = []
    for tool in ("ffmpeg", "yt-dlp"):
        resolved = which(tool)
        if not resolved:
            errors.append(
                f"{tool} is missing from PATH; install it and restart ReelBrain."
            )
    if not getattr(settings, "categories", None):
        errors.append("config.yaml has no categories; add at least one category.")
    if not getattr(settings.llm, "order", None):
        errors.append("config.yaml has no LLM provider order; configure llm.order.")
    usable = False
    for name in settings.llm.order:
        provider = settings.llm.providers.get(name)
        if provider is None or name == "ollama":
            continue
        key_env = provider.key_env
        key = env.get(key_env, "").strip() if key_env else ""
        if key and not (key.startswith("<") and key.endswith(">")):
            if provider.model and not provider.model.startswith("<"):
                usable = True
                break
    if not usable:
        errors.append(
            "No configured cloud LLM is usable; set a key for a provider in llm.order."
        )
    return errors


def require_startup(settings: Any) -> None:
    errors = startup_errors(settings)
    if errors:
        raise RuntimeError("Startup checks failed:\n" + "\n".join(errors))
