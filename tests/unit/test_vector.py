from __future__ import annotations

import numpy as np

from reelbrain.db.connection import connect
from reelbrain.search.vector import (
    NumpyBlobBackend,
    SqliteVecBackend,
    VectorError,
    create_backend,
)


def test_numpy_backend_returns_fixed_set_nearest_results() -> None:
    connection = connect(":memory:")
    for reel_id in (1, 2, 3):
        connection.execute(
            "INSERT INTO reels(id, shortcode, url) VALUES (?, ?, ?)",
            (
                reel_id,
                f"CODE{reel_id}",
                f"https://www.instagram.com/reel/CODE{reel_id}/",
            ),
        )
    connection.commit()
    backend = NumpyBlobBackend(connection)
    for reel_id, value in (
        (1, [1.0, 0.0]),
        (2, [0.8, 0.2]),
        (3, [0.0, 1.0]),
    ):
        backend.upsert(reel_id, value)

    assert [item[0] for item in backend.knn([1.0, 0.0], 3)] == [1, 2, 3]
    backend.upsert(3, [0.9, 0.1])
    assert backend.knn([1.0, 0.0], 1)[0][0] == 1


def test_backend_selection_uses_numpy_without_sqlite_vec() -> None:
    connection = connect(":memory:", load_vector_extension=False)

    assert isinstance(create_backend(connection), NumpyBlobBackend)


def test_sqlite_vec_backend_reports_unavailable_cleanly() -> None:
    connection = connect(":memory:", load_vector_extension=False)
    backend = SqliteVecBackend(connection)

    try:
        backend.upsert(1, np.array([1.0, 0.0], dtype=np.float32))
    except VectorError as error:
        assert "not available" in str(error)
    else:
        raise AssertionError("sqlite-vec unexpectedly available in this test")


def test_sqlite_vec_backend_upsert_replaces_existing_row() -> None:
    connection = connect(":memory:")
    backend = create_backend(connection)
    if not isinstance(backend, SqliteVecBackend):
        return

    first = np.array([1.0, 0.0] + [0.0] * 382, dtype=np.float32)
    second = np.array([0.0, 1.0] + [0.0] * 382, dtype=np.float32)
    backend.upsert(1, first)
    backend.upsert(1, second)

    rows = connection.execute("SELECT rowid FROM reels_vec").fetchall()
    assert [row[0] for row in rows] == [1]
    nearest = backend.knn(second, 1)
    assert nearest[0][0] == 1
    assert nearest[0][1] < 1e-6


def test_backends_return_equivalent_fixed_set_results() -> None:
    connection = connect(":memory:")
    if not isinstance(create_backend(connection), SqliteVecBackend):
        return

    for reel_id in (1, 2, 3):
        connection.execute(
            "INSERT INTO reels(id, shortcode, url) VALUES (?, ?, ?)",
            (
                reel_id,
                f"CODE{reel_id}",
                f"https://www.instagram.com/reel/CODE{reel_id}/",
            ),
        )
    connection.commit()
    sqlite_backend = SqliteVecBackend(connection)
    numpy_backend = NumpyBlobBackend(connection)
    values = (
        (1, np.array([1.0, 0.0] + [0.0] * 382, dtype=np.float32)),
        (2, np.array([0.8, 0.2] + [0.0] * 382, dtype=np.float32)),
        (3, np.array([0.0, 1.0] + [0.0] * 382, dtype=np.float32)),
    )
    for reel_id, value in values:
        numpy_backend.upsert(reel_id, value)
        sqlite_backend.upsert(reel_id, value)

    query = np.array([1.0, 0.0] + [0.0] * 382, dtype=np.float32)
    numpy_results = numpy_backend.knn(query, 3)
    sqlite_results = sqlite_backend.knn(query, 3)
    assert [item[0] for item in sqlite_results] == [item[0] for item in numpy_results]
