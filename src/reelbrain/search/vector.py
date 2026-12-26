"""Vector storage with sqlite-vec and NumPy BLOB backends."""

from __future__ import annotations

import sqlite3
from abc import ABC, abstractmethod
from dataclasses import dataclass

import numpy as np


class VectorError(RuntimeError):
    """Raised when a vector cannot be stored or searched."""


def _vector(value: object) -> np.ndarray:
    result = np.asarray(value, dtype=np.float32)
    if result.ndim != 1 or result.size == 0:
        raise VectorError("vectors must be non-empty one-dimensional arrays")
    return result


class VectorBackend(ABC):
    """Common vector storage interface."""

    @abstractmethod
    def upsert(self, reel_id: int, vec: object) -> None:
        """Insert or replace a reel embedding."""

    @abstractmethod
    def knn(self, vec: object, k: int) -> list[tuple[int, float]]:
        """Return reel IDs and distances ordered nearest-first."""


@dataclass
class NumpyBlobBackend(VectorBackend):
    """Portable float32 BLOB backend with an in-memory read cache."""

    connection: sqlite3.Connection

    def __post_init__(self) -> None:
        self._cache: dict[int, np.ndarray] | None = None

    def _load_cache(self) -> dict[int, np.ndarray]:
        if self._cache is None:
            self._cache = {
                int(row["reel_id"]): np.frombuffer(row["vec"], dtype=np.float32).copy()
                for row in self.connection.execute(
                    "SELECT reel_id, vec FROM reel_embeddings"
                )
            }
        return self._cache

    def upsert(self, reel_id: int, vec: object) -> None:
        value = _vector(vec)
        self.connection.execute(
            "INSERT INTO reel_embeddings(reel_id, vec) VALUES (?, ?) "
            "ON CONFLICT(reel_id) DO UPDATE SET vec=excluded.vec",
            (reel_id, value.tobytes()),
        )
        self.connection.commit()
        self._load_cache()[reel_id] = value.copy()

    def knn(self, vec: object, k: int) -> list[tuple[int, float]]:
        if k <= 0:
            return []
        query = _vector(vec)
        rows: list[tuple[int, float]] = []
        for reel_id, value in self._load_cache().items():
            if value.shape != query.shape:
                continue
            query_norm = np.linalg.norm(query)
            value_norm = np.linalg.norm(value)
            distance = (
                1.0
                if query_norm == 0 or value_norm == 0
                else float(1.0 - np.dot(query, value) / (query_norm * value_norm))
            )
            rows.append((reel_id, distance))
        return sorted(rows, key=lambda item: (item[1], item[0]))[:k]


@dataclass
class SqliteVecBackend(VectorBackend):
    """sqlite-vec virtual-table backend."""

    connection: sqlite3.Connection

    def _ensure_available(self) -> None:
        exists = self.connection.execute(
            "SELECT 1 FROM sqlite_master WHERE name = 'reels_vec'"
        ).fetchone()
        if exists is None:
            raise VectorError("sqlite-vec is not available")

    def upsert(self, reel_id: int, vec: object) -> None:
        self._ensure_available()
        value = _vector(vec)
        # sqlite-vec rejects INSERT OR REPLACE on a duplicate rowid, so replace
        # explicitly within one transaction.
        self.connection.execute("DELETE FROM reels_vec WHERE rowid = ?", (reel_id,))
        self.connection.execute(
            "INSERT INTO reels_vec(rowid, embedding) VALUES (?, ?)",
            (reel_id, value.tobytes()),
        )
        self.connection.commit()

    def knn(self, vec: object, k: int) -> list[tuple[int, float]]:
        if k <= 0:
            return []
        self._ensure_available()
        value = _vector(vec)
        rows = self.connection.execute(
            "SELECT rowid, distance FROM reels_vec "
            "WHERE embedding MATCH ? AND k = ? ORDER BY distance",
            (value.tobytes(), k),
        )
        return [(int(row[0]), float(row[1])) for row in rows]


def create_backend(connection: sqlite3.Connection) -> VectorBackend:
    """Select sqlite-vec when loaded, otherwise use the NumPy fallback."""
    exists = connection.execute(
        "SELECT 1 FROM sqlite_master WHERE name = 'reels_vec'"
    ).fetchone()
    return SqliteVecBackend(connection) if exists else NumpyBlobBackend(connection)


def upsert(connection: sqlite3.Connection, reel_id: int, vec: object) -> None:
    """Upsert through the backend selected for this connection."""
    create_backend(connection).upsert(reel_id, vec)


def knn(connection: sqlite3.Connection, vec: object, k: int) -> list[tuple[int, float]]:
    """Run nearest-neighbor search through the selected backend."""
    return create_backend(connection).knn(vec, k)
