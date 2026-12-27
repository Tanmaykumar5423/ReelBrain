from __future__ import annotations

import csv
import io
import json
import zipfile
from datetime import UTC, datetime

import pytest

from reelbrain.db.connection import connect
from reelbrain.export import (
    export_bytes,
    export_csv,
    export_ics,
    export_json,
    format_reel_note,
    slugify,
    vault_files,
)


def _database():
    connection = connect(":memory:", load_vector_extension=False)
    connection.execute(
        "INSERT INTO reels(shortcode, url, title, category, summary, caption, "
        "transcript, tags, key_points, action_items, deadline, saved_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            "ABC",
            "https://instagram.test/reel/ABC",
            "Study plan, revised",
            "career",
            "Revision summary",
            "Caption",
            "Full transcript",
            json.dumps(["focus", "study"]),
            json.dumps(["Point one"]),
            json.dumps(["Do this"]),
            "2026-12-31",
            "2026-12-26T10:00:00Z",
        ),
    )
    connection.execute(
        "INSERT INTO reels(shortcode, url, title, category, saved_at) "
        "VALUES ('DEF', 'https://instagram.test/reel/DEF', 'Money tips', 'finance', "
        "'2026-12-27T10:00:00Z')"
    )
    connection.commit()
    return connection


def test_export_json_includes_decoded_lists_and_count() -> None:
    payload = json.loads(
        export_json(_database(), now=datetime(2026, 12, 27, tzinfo=UTC))
    )
    assert payload["exported_at"] == "2026-12-27T00:00:00Z"
    assert payload["count"] == 2
    assert payload["reels"][0]["tags"] == ["focus", "study"]
    assert payload["reels"][0]["key_points"] == ["Point one"]


def test_export_csv_has_headers_and_joined_lists() -> None:
    rows = list(csv.DictReader(io.StringIO(export_csv(_database()))))
    assert len(rows) == 2
    assert rows[0]["shortcode"] == "ABC"
    assert rows[0]["tags"] == "focus; study"
    assert rows[0]["action_items"] == "Do this"


def test_export_ics_contains_all_day_deadline_event() -> None:
    calendar = export_ics(_database(), now=datetime(2026, 12, 27, tzinfo=UTC))
    assert calendar.startswith("BEGIN:VCALENDAR\r\n")
    assert "UID:reelbrain-reel-1@reelbrain.local" in calendar
    assert "DTSTART;VALUE=DATE:20261231" in calendar
    assert "DTEND;VALUE=DATE:20270101" in calendar
    assert "SUMMARY:Study plan\\, revised" in calendar


def test_obsidian_vault_contains_notes_categories_and_index() -> None:
    files = vault_files(_database())
    note_paths = sorted(path for path in files if path.startswith("Reels/"))
    assert note_paths == [
        "Reels/0001-study-plan-revised.md",
        "Reels/0002-money-tips.md",
    ]
    note = files["Reels/0001-study-plan-revised.md"]
    assert "# Study plan, revised" in note
    assert 'tags: ["reel", "career", "focus", "study"]' in note
    assert "- [ ] Do this" in note
    assert "## Transcript" in note
    assert "Categories/career.md" in files
    assert "ReelBrain.md" in files
    assert "Exported 2 reels." in files["ReelBrain.md"]
    assert (
        "[[0001-study-plan-revised|Study plan, revised]]"
        in files["Categories/career.md"]
    )


def test_format_reel_note_handles_unicode_and_slugify_safety() -> None:
    assert slugify("  Héllo World!!  ") == "hello-world"
    assert slugify("???") == "reel"
    connection = _database()
    row = dict(connection.execute("SELECT * FROM reels WHERE id=1").fetchone())
    row["title"] = "पढ़ाई की योजना"
    note = format_reel_note(row)
    assert "पढ़ाई की योजना" in note


def test_export_bytes_dispatches_and_rejects_unknown_format() -> None:
    connection = _database()
    for fmt, filename in (
        ("json", "reelbrain-library.json"),
        ("csv", "reelbrain-library.csv"),
        ("ics", "reelbrain-deadlines.ics"),
        ("md", "reelbrain-vault.zip"),
        ("obsidian", "reelbrain-vault.zip"),
    ):
        name, payload = export_bytes(connection, fmt)
        assert name == filename
        assert payload
    _, vault = export_bytes(connection, "vault")
    with zipfile.ZipFile(io.BytesIO(vault)) as archive:
        assert "README.md" in archive.namelist()
    with pytest.raises(ValueError, match="Unsupported"):
        export_bytes(connection, "pdf")
