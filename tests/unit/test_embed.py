from __future__ import annotations

import sys
import types

from reelbrain.search.embed import Embedder, embedding_text


class FakeModel:
    def __init__(self) -> None:
        self.calls: list[list[str]] = []

    def embed(self, texts):
        values = list(texts)
        self.calls.append(values)
        return [[0.1] * 384 for _ in values]


def test_embedding_text_matches_contract() -> None:
    text = embedding_text(
        {
            "title": "Title",
            "summary": "Summary",
            "tags": '["ai", "ml"]',
            "category": "ai",
            "transcript": "t" * 500,
        },
        category_label="AI and ML",
    )
    assert text.startswith("Title. Summary Tags: ai, ml. Category: AI and ML.")
    assert text.endswith("t" * 400)


def test_embedder_is_lazy_and_supports_batch() -> None:
    created: list[bool] = []
    model = FakeModel()
    embedder = Embedder(model_factory=lambda: created.append(True) or model)
    assert created == []
    vectors = embedder.embed_many(
        [
            {"title": "One", "summary": "A", "tags": [], "category": "other"},
            {"title": "Two", "summary": "B", "tags": [], "category": "other"},
        ]
    )
    assert created == [True]
    assert len(vectors) == 2
    assert all(len(vector) == 384 for vector in vectors)


def test_embedder_uses_cached_model_before_downloading(monkeypatch) -> None:
    calls: list[dict[str, object]] = []

    class FakeTextEmbedding:
        def __init__(self, **kwargs):
            calls.append(kwargs)
            if kwargs.get("local_files_only"):
                raise ValueError("not cached")
            self.model = FakeModel()

        def embed(self, texts):
            return self.model.embed(texts)

    monkeypatch.setitem(
        sys.modules, "fastembed", types.SimpleNamespace(TextEmbedding=FakeTextEmbedding)
    )
    embedder = Embedder(model_name="BAAI/bge-small-en-v1.5")
    vector = embedder.embed({"title": "Cached"})

    assert len(vector) == 384
    assert calls == [
        {"model_name": "BAAI/bge-small-en-v1.5", "local_files_only": True},
        {"model_name": "BAAI/bge-small-en-v1.5"},
    ]
