from __future__ import annotations

import sqlite3

from reelbrain.db.connection import connect
from reelbrain.search.fts import build_query, search


def seed() -> sqlite3.Connection:
    connection = connect(":memory:", load_vector_extension=False)
    connection.execute(
        "INSERT INTO reels(shortcode,url,title,summary,transcript) "
        "VALUES ('ONE','https://instagram.com/reel/ONE','Binary search','trees',"
        "'binary search transcript')"
    )
    connection.execute(
        "INSERT INTO reels(shortcode,url,title,summary,transcript) "
        "VALUES ('TWO','https://instagram.com/reel/TWO','Study tips','binary',"
        "'unrelated transcript')"
    )
    connection.commit()
    return connection


def test_build_query_sanitizes_operators_quotes_parentheses_and_unicode() -> None:
    query = build_query('"unbalanced quote AND OR NEAR C++ (templates) हिंदी')
    assert "NEAR(" not in query
    assert "OR" in query
    assert query


def test_search_prefixes_words_and_weights_title_matches_first() -> None:
    connection = seed()
    assert build_query("refer") == '"refer"*'
    connection.execute(
        "INSERT INTO reels(shortcode,url,title) VALUES "
        "('THREE','https://instagram.com/reel/THREE','Referral tips')"
    )
    connection.commit()
    assert search(connection, "refer", limit=10)[0]["shortcode"] == "THREE"
    rows = search(connection, "binary", limit=10)
    assert rows[0]["title"] == "Binary search"


def test_empty_query_returns_no_fts_rows() -> None:
    connection = seed()
    assert search(connection, "   ") == []
