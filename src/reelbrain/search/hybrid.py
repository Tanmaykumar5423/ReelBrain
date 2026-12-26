"""Hybrid keyword/semantic search with filters and RRF fusion."""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from .fts import search as fts_search


@dataclass(frozen=True)
class ParsedSearch:
    text: str
    filters: dict[str, Any]


def parse_search(query: str) -> ParsedSearch:
    filters: dict[str, Any] = {}

    def replace(match: re.Match[str]) -> str:
        key, value = match.group(1), match.group(2)
        if key == "cat":
            filters["category"] = value
        elif key == "status":
            filters["status"] = value
        else:
            try:
                filters["since"] = int(value)
            except ValueError:
                pass
        return ""

    text = re.sub(r"\b(cat|status|since):([^\s]+)", replace, query, flags=re.I)
    return ParsedSearch(" ".join(text.split()), filters)


def fuse_rankings(
    fts: list[tuple[int, float]],
    vectors: list[tuple[int, float]],
    *,
    saved_at: dict[int, str] | None = None,
    rrf_k: int = 60,
) -> list[tuple[int, float]]:
    scores: dict[int, float] = {}
    for rank, (reel_id, _score) in enumerate(fts, start=1):
        scores[reel_id] = round(scores.get(reel_id, 0) + 1 / (rrf_k + rank), 12)
    for rank, (reel_id, _score) in enumerate(vectors, start=1):
        scores[reel_id] = round(scores.get(reel_id, 0) + 1 / (rrf_k + rank), 12)
    dates = saved_at or {}

    def sort_key(item: tuple[int, float]) -> tuple[float, float, int]:
        saved = dates.get(item[0], "")
        try:
            timestamp = datetime.fromisoformat(saved.replace("Z", "+00:00")).timestamp()
        except (TypeError, ValueError):
            timestamp = float("-inf")
        return (-item[1], -timestamp, -item[0])

    return sorted(
        scores.items(),
        key=sort_key,
    )


def search(
    connection: sqlite3.Connection,
    query: str,
    *,
    fts=fts_search,
    vectors=None,
    embedder=None,
    vector_backend=None,
    limit: int = 20,
    rrf_k: int = 60,
    valid_categories: set[str] | None = None,
) -> list[sqlite3.Row]:
    parsed = parse_search(query)
    filters = parsed.filters
    if (
        valid_categories
        and filters.get("category") not in valid_categories
        and filters.get("category")
    ):
        raise ValueError(
            f"Unknown category. Valid categories: {', '.join(sorted(valid_categories))}"
        )

    clauses = ["status != 'archived'"]
    params: list[Any] = []
    if filters.get("status"):
        clauses = ["status = ?"]
        params.append(filters["status"])
    if filters.get("category"):
        clauses.append("category = ?")
        params.append(filters["category"])
    if filters.get("since") is not None:
        cutoff = datetime.now(UTC) - timedelta(days=filters["since"])
        clauses.append("saved_at >= ?")
        params.append(cutoff.isoformat().replace("+00:00", "Z"))
    where = " AND ".join(clauses)
    allowed = {
        row["id"]
        for row in connection.execute(f"SELECT id FROM reels WHERE {where}", params)
    }
    if parsed.text:
        fts_rows = fts(connection, parsed.text, limit=limit * 2)
        fts_ranking = []
        for index, row in enumerate(fts_rows, start=1):
            if isinstance(row, tuple | list):
                reel_id, score = row[0], row[1] if len(row) > 1 else index
            else:
                reel_id = row["id"]
                score = row["rank"] if "rank" in row.keys() else index
            if reel_id in allowed:
                fts_ranking.append((reel_id, score))
    else:
        fts_ranking = []
    if vectors and parsed.text:
        vector_ranking = vectors(parsed.text, limit=limit * 2)
    elif vector_backend and embedder and parsed.text:
        query_vector = embedder.embed({"title": parsed.text})
        vector_ranking = vector_backend.knn(query_vector, limit * 2)
    else:
        vector_ranking = []
    fused = fuse_rankings(
        fts_ranking,
        [item for item in vector_ranking if item[0] in allowed],
        saved_at={
            row["id"]: row["saved_at"]
            for row in connection.execute(
                f"SELECT id, saved_at FROM reels WHERE {where}", params
            )
        },
        rrf_k=rrf_k,
    )
    if not parsed.text:
        fused = [
            (row["id"], 0)
            for row in connection.execute(
                "SELECT id FROM reels WHERE "
                f"{where} ORDER BY saved_at DESC, id DESC LIMIT ?",
                [*params, limit],
            )
        ]
    return [
        connection.execute("SELECT * FROM reels WHERE id=?", (reel_id,)).fetchone()
        for reel_id, _score in fused[:limit]
    ]
