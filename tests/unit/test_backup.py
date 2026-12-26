from __future__ import annotations

import sqlite3
from datetime import UTC, datetime, timedelta

import pytest

from reelbrain.db.connection import DatabaseIntegrityError, connect
from reelbrain.scheduling.backup import backup_database


def test_vacuum_backup_is_valid_and_prunes_to_retention(tmp_path):
    source = tmp_path / "reelbrain.db"
    connection = sqlite3.connect(source)
    connection.execute("CREATE TABLE sample(value TEXT)")
    connection.execute("INSERT INTO sample VALUES ('hello')")
    connection.commit()
    connection.close()
    now = datetime(2026, 1, 1, tzinfo=UTC)
    outputs = [
        backup_database(
            source, tmp_path / "backups", keep=2, now=now + timedelta(days=i)
        )
        for i in range(3)
    ]
    remaining = sorted((tmp_path / "backups").glob("reelbrain-*.sqlite3"))
    assert len(remaining) == 2
    copied = sqlite3.connect(outputs[-1])
    assert copied.execute("SELECT value FROM sample").fetchone() == ("hello",)
    copied.close()


def test_startup_quick_check_rejects_corrupt_database_with_restore_hint(tmp_path):
    path = tmp_path / "broken.db"
    path.write_bytes(b"not sqlite data")
    with pytest.raises(
        (DatabaseIntegrityError, sqlite3.DatabaseError), match="(?i)restore|database"
    ):
        connect(path, load_vector_extension=False)
