"""Deterministic validation and cleanup of model enrichment."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

from .schema import ReelEnrichment


@dataclass(frozen=True)
class ProcessedEnrichment:
    enrichment: ReelEnrichment
    partial: bool
    ask_timing: bool
    create_reminders: bool

    def __getattr__(self, name: str):
        return getattr(self.enrichment, name)


def _title(value: str) -> str:
    if len(value) <= 80:
        return value
    cut = value[:79].rsplit(" ", 1)[0].rstrip()
    return f"{cut}…"


def postprocess(
    enrichment: ReelEnrichment,
    *,
    categories: list[str],
    today: date | None = None,
    caption: str = "",
    upload_date: date | None = None,
) -> ProcessedEnrichment:
    current = today or date.today()
    values = enrichment.model_dump()
    values["category"] = (
        enrichment.category if enrichment.category in categories else "other"
    )
    tags: list[str] = []
    for tag in enrichment.tags:
        normalized = tag.strip().lower().lstrip("#")
        if normalized and normalized not in tags:
            tags.append(normalized)
    values["tags"] = tags[:8]
    values["title"] = _title(enrichment.title)
    deadline = enrichment.deadline
    parsed: date | None = None
    if deadline:
        try:
            parsed = date.fromisoformat(deadline)
        except ValueError:
            pass
    if (
        parsed is None
        or (upload_date is not None and parsed < upload_date)
        or parsed < current - timedelta(days=1)
        or parsed > current + timedelta(days=400)
    ):
        values["deadline"] = None
    partial = not bool(enrichment.summary.strip())
    if partial:
        values["summary"] = caption[:200]
    low_confidence = values[
        "deadline"
    ] is not None and enrichment.deadline_confidence in {None, "low"}
    ask_timing = (
        enrichment.time_sensitive and values["deadline"] is None
    ) or low_confidence
    create_reminders = values["deadline"] is not None and not low_confidence
    return ProcessedEnrichment(
        ReelEnrichment.model_validate(values), partial, ask_timing, create_reminders
    )
