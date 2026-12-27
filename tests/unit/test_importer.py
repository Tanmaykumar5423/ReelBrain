from __future__ import annotations

import json
import zipfile

import pytest

from reelbrain.db.connection import connect
from reelbrain.importer import import_path


def test_import_saved_json_ignores_likes_comments_and_deduplicates(tmp_path):
    root = tmp_path / "export"
    saved = root / "saved"
    saved.mkdir(parents=True)
    (saved / "saved_posts.json").write_text(
        json.dumps(
            {
                "items": [
                    {"url": "https://www.instagram.com/reel/ONE/"},
                    {"url": "https://www.instagram.com/reel/ONE/?x=1"},
                    {"url": "https://www.instagram.com/p/TWO/"},
                    {"url": "https://www.instagram.com/reel/THREE/"},
                    {"url": "https://www.instagram.com/reel/FOUR/"},
                    {"url": "https://www.instagram.com/reel/FIVE/"},
                ]
            }
        )
    )
    (root / "likes.json").write_text("https://www.instagram.com/reel/IGNORED/")
    (root / "comments.json").write_text("https://www.instagram.com/reel/IGNORED2/")
    connection = connect(":memory:", load_vector_extension=False)

    result = import_path(root, connection)

    assert result.found == 5
    assert result.new == 5
    assert result.already_saved == 0
    assert connection.execute("SELECT COUNT(*) FROM reels").fetchone()[0] == 5
    assert connection.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == 5
    assert (
        connection.execute("SELECT DISTINCT source FROM reels").fetchone()[0]
        == "import"
    )
    assert connection.execute("SELECT DISTINCT priority FROM jobs").fetchone()[0] == 0


def test_import_saved_json_supports_facebook_reels_and_deduplicates(tmp_path):
    saved = tmp_path / "saved"
    saved.mkdir()
    (saved / "saved_posts.json").write_text(
        json.dumps(
            {
                "items": [
                    {"url": "https://www.facebook.com/reel/636216875539019/"},
                    {"url": "https://m.facebook.com/watch/?v=636216875539019"},
                    {"url": "https://www.instagram.com/reel/ONE/"},
                    {"url": "https://www.facebook.com/creator/reels/"},
                ]
            }
        )
    )
    connection = connect(":memory:", load_vector_extension=False)

    result = import_path(tmp_path, connection)

    assert result.found == 2
    assert result.new == 2
    assert result.already_saved == 0
    assert result.shortcodes == ["fb_636216875539019", "ONE"]
    rows = {
        row["shortcode"]: row["url"]
        for row in connection.execute("SELECT shortcode, url FROM reels")
    }
    assert rows == {
        "fb_636216875539019": "https://www.facebook.com/reel/636216875539019/",
        "ONE": "https://www.instagram.com/reel/ONE/",
    }
    assert connection.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == 2


def test_import_html_zip_skips_existing_and_accepts_posts(tmp_path):
    html = tmp_path / "saved.html"
    html.write_text(
        "https:\\/\\/www.instagram.com\\/reel\\/ONE\\/ https://www.instagram.com/p/TWO/"
    )
    archive = tmp_path / "export.zip"
    with zipfile.ZipFile(archive, "w") as zipped:
        zipped.write(html, "saved/saved.html")
    connection = connect(":memory:", load_vector_extension=False)
    connection.execute("INSERT INTO reels(shortcode, url) VALUES ('ONE', 'existing')")
    connection.commit()

    result = import_path(archive, connection)

    assert result.found == 2
    assert result.new == 1
    assert result.already_saved == 1
    assert result.shortcodes == ["TWO"]


def test_import_without_saved_file_and_empty_folder_are_actionable(tmp_path):
    connection = connect(":memory:", load_vector_extension=False)
    other = tmp_path / "likes.json"
    other.write_text("https://www.instagram.com/reel/ONE/")

    result = import_path(tmp_path, connection)
    assert result.new == 0
    assert "saved" in result.message.lower()
    assert "likes.json" in result.message

    empty_folder = tmp_path / "empty"
    empty_folder.mkdir()
    empty = import_path(empty_folder, connection)
    assert "nothing found" in empty.message.lower()


def test_import_rejects_unsafe_zip_member(tmp_path):
    archive = tmp_path / "unsafe.zip"
    with zipfile.ZipFile(archive, "w") as zipped:
        zipped.writestr("../saved/posts.json", "https://www.instagram.com/reel/ONE/")
    connection = connect(":memory:", load_vector_extension=False)

    with pytest.raises(ValueError, match="unsafe path"):
        import_path(archive, connection)


def test_import_mixed_urls_filters_only_reels_and_posts(tmp_path):
    saved = tmp_path / "saved"
    saved.mkdir()
    content = """
    Check out my profile: https://www.instagram.com/tech_guru/
    Here is an external link: https://example.com/reel/FAKE123/
    Valid reel: https://www.instagram.com/reel/VALID_REEL_1/
    Valid post: https://www.instagram.com/p/VALID_POST_2/
    Another profile: https://instagram.com/developer/
    """
    (saved / "saved_items.html").write_text(content)
    connection = connect(":memory:", load_vector_extension=False)

    result = import_path(tmp_path, connection)
    assert result.found == 2
    assert set(result.shortcodes) == {"VALID_REEL_1", "VALID_POST_2"}


def test_import_500_urls_enqueued_in_one_transaction(tmp_path):
    import time

    saved = tmp_path / "saved"
    saved.mkdir()
    urls = [
        {"url": f"https://www.instagram.com/reel/REEL_{i:04d}/"} for i in range(500)
    ]
    (saved / "saved_bulk.json").write_text(json.dumps({"items": urls}))
    connection = connect(":memory:", load_vector_extension=False)

    start = time.perf_counter()
    result = import_path(tmp_path, connection)
    elapsed = time.perf_counter() - start

    assert result.found == 500
    assert result.new == 500
    assert elapsed < 5.0  # Completes in seconds
    assert connection.execute("SELECT COUNT(*) FROM reels").fetchone()[0] == 500
    assert connection.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == 500
