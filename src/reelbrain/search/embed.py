"""Lazy local fastembed support."""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from typing import Any


def embedding_text(
    record: Mapping[str, Any], *, category_label: str | None = None
) -> str:
    tags = record.get("tags", [])
    if isinstance(tags, str):
        try:
            tags = json.loads(tags)
        except json.JSONDecodeError:
            tags = [tags]
    tag_text = ", ".join(str(tag) for tag in tags)
    category = category_label or str(record.get("category") or "Other")
    transcript = str(record.get("transcript") or "")[:400]
    return (
        f"{record.get('title') or 'Untitled reel'}. "
        f"{record.get('summary') or ''} Tags: {tag_text}. "
        f"Category: {category}."
        f"{transcript}"
    )


class Embedder:
    def __init__(
        self,
        *,
        model_name: str = "BAAI/bge-small-en-v1.5",
        model_factory: Callable[[], Any] | None = None,
    ) -> None:
        self.model_name = model_name
        self.model_factory = model_factory or self._default_factory
        self._model: Any | None = None

    def _default_factory(self) -> Any:
        from fastembed import TextEmbedding

        try:
            return TextEmbedding(model_name=self.model_name, local_files_only=True)
        except ValueError:
            return TextEmbedding(model_name=self.model_name)

    @property
    def model(self) -> Any:
        if self._model is None:
            self._model = self.model_factory()
        return self._model

    def embed_many(
        self,
        records: Sequence[Mapping[str, Any]],
        *,
        category_labels: Mapping[str, str] | None = None,
    ) -> list[list[float]]:
        texts = [
            embedding_text(
                record,
                category_label=(category_labels or {}).get(str(record.get("category"))),
            )
            for record in records
        ]
        return [list(vector) for vector in self.model.embed(texts)]

    def embed(
        self,
        record: Mapping[str, Any],
        *,
        category_label: str | None = None,
    ) -> list[float]:
        return self.embed_many(
            [record],
            category_labels={str(record.get("category")): category_label or ""},
        )[0]
