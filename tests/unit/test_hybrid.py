from __future__ import annotations

import sqlite3
from datetime import UTC, datetime, timedelta

from reelbrain.db.connection import connect
from reelbrain.search.hybrid import (
    fuse_rankings,
    parse_search,
    search,
)


def _days_ago(days: int) -> str:
    return (datetime.now(UTC) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")


def database() -> sqlite3.Connection:
    connection = connect(":memory:", load_vector_extension=False)
    connection.execute(
        "INSERT INTO reels(shortcode,url,title,category,status,saved_at) VALUES "
        "('ONE','u1','One','dsa','new',?)",
        (_days_ago(1),),
    )
    connection.execute(
        "INSERT INTO reels(shortcode,url,title,category,status,saved_at) VALUES "
        "('TWO','u2','Two','ai','archived',?)",
        (_days_ago(2),),
    )
    connection.commit()
    return connection


def test_parse_search_extracts_filters_and_text() -> None:
    parsed = parse_search("  cat:dsa status:new since:7 binary search ")
    assert parsed.text == "binary search"
    assert parsed.filters == {"category": "dsa", "status": "new", "since": 7}


def test_rrf_fusion_prefers_results_in_both_lists_and_tie_is_newer() -> None:
    fused = fuse_rankings(
        [(1, 0.1), (2, 0.2)],
        [(2, 0.1), (1, 0.2)],
        saved_at={1: "2026-10-24", 2: "2026-10-25"},
        rrf_k=60,
    )
    assert fused[0][0] in {1, 2}
    assert fused[0][1] == fused[1][1]
    assert fused[0][0] == 2


def test_hybrid_filters_archived_by_default_and_allows_explicit_status() -> None:
    connection = database()

    def fts(_connection, _text, **_kwargs):
        return [(1, 0.1), (2, 0.2)]

    def vectors(_text, **_kwargs):
        return [(2, 0.1), (1, 0.2)]

    assert [
        row["id"] for row in search(connection, "two", fts=fts, vectors=vectors)
    ] == [1]
    assert [
        row["id"]
        for row in search(
            connection,
            "status:archived",
            fts=fts,
            vectors=vectors,
        )
    ] == [2]


def test_hybrid_supports_vector_only_results_and_combined_filters() -> None:
    connection = database()

    def vectors(_text, **_kwargs):
        return [(1, 0.1), (2, 0.2)]

    assert [
        row["id"]
        for row in search(
            connection,
            "cat:dsa status:new since:7 unrelated wording",
            fts=lambda *_args, **_kwargs: [],
            vectors=vectors,
        )
    ] == [1]


def test_empty_filtered_search_lists_newest_first() -> None:
    connection = database()

    assert [row["id"] for row in search(connection, "status:archived")] == [2]
