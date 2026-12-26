from __future__ import annotations

import sqlite3
import threading

from reelbrain.db.connection import connect


def test_connect_applies_pragmas_and_row_factory(tmp_path) -> None:
    connection = connect(tmp_path / "reelbrain.db")

    assert connection.row_factory is sqlite3.Row
    assert connection.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    assert connection.execute("PRAGMA synchronous").fetchone()[0] == 1
    assert connection.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    assert connection.execute("PRAGMA busy_timeout").fetchone()[0] == 5000


def test_two_connections_can_read_and_write_without_lock_errors(tmp_path) -> None:
    path = tmp_path / "reelbrain.db"
    first = connect(path)
    second = connect(path)
    errors: list[Exception] = []
    barrier = threading.Barrier(2)

    def write(connection: sqlite3.Connection, prefix: str) -> None:
        try:
            barrier.wait()
            for index in range(10):
                connection.execute(
                    "INSERT INTO reels(shortcode, url) VALUES (?, ?)",
                    (
                        f"{prefix}{index}",
                        f"https://www.instagram.com/reel/{prefix}{index}/",
                    ),
                )
                connection.commit()
        except Exception as error:
            errors.append(error)

    threads = [
        threading.Thread(target=write, args=(first, "A")),
        threading.Thread(target=write, args=(second, "B")),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert errors == []
    assert first.execute("SELECT count(*) FROM reels").fetchone()[0] == 20
