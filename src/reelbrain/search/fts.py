"""Safe FTS5 query construction and weighted keyword search."""

from __future__ import annotations

import re
import sqlite3

from .hindi import expand_tokens

TOKEN_RE = re.compile(r"[^\w\u0900-\u097f]+", re.UNICODE)


def tokenize(query: str) -> list[str]:
    tokens = []
    for part in query.split():
        token = TOKEN_RE.sub("", part)
        if token:
            tokens.append(token)
    return tokens


def build_query(query: str) -> str:
    tokens = expand_tokens(tokenize(query))
    if not tokens:
        return ""
    terms = []
    for token in tokens:
        escaped = token.replace('"', '""')
        suffix = "*" if len(token) >= 3 else ""
        terms.append(f'"{escaped}"{suffix}')
    return " OR ".join(terms)


def search(
    connection: sqlite3.Connection,
    query: str,
    *,
    limit: int = 20,
) -> list[sqlite3.Row]:
    fts_query = build_query(query)
    if not fts_query or limit <= 0:
        return []
    return list(
        connection.execute(
            "SELECT reels.*, bm25(reels_fts, 10.0, 6.0, 8.0, 2.0, 1.0, 1.0) "
            "AS rank FROM reels_fts JOIN reels ON reels.id = reels_fts.rowid "
            "WHERE reels_fts MATCH ? ORDER BY rank, reels.saved_at DESC, reels.id DESC "
            "LIMIT ?",
            (fts_query, limit),
        )
    )
