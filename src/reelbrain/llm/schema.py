"""Validated LLM enrichment data and tolerant response parsing."""

from __future__ import annotations

import json
import re
from typing import Literal

from pydantic import BaseModel, Field


class ReelEnrichment(BaseModel):
    title: str = Field(default="Untitled reel", max_length=500)
    summary: str = ""
    category: str = "other"
    tags: list[str] = []
    key_points: list[str] = []
    action_items: list[str] = []
    time_sensitive: bool = False
    deadline: str | None = None
    deadline_confidence: Literal["high", "medium", "low"] | None = None
    deadline_reason: str | None = None
    source_language: str | None = None


def parse_enrichment(text: str) -> ReelEnrichment:
    cleaned = text.strip()
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", cleaned, flags=re.I)
    decoder = json.JSONDecoder()
    for index, character in enumerate(cleaned):
        if character != "{":
            continue
        try:
            value, _ = decoder.raw_decode(cleaned[index:])
        except json.JSONDecodeError:
            continue
        if isinstance(value, dict):
            return ReelEnrichment.model_validate(value)
    raise ValueError("response does not contain a JSON object")
