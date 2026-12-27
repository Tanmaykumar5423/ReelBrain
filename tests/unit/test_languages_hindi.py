from __future__ import annotations

from reelbrain.db.connection import connect
from reelbrain.languages import language_label, normalize_language
from reelbrain.search.fts import build_query, search
from reelbrain.search.hindi import (
    expand_tokens,
    has_devanagari,
    split_words,
    token_variants,
    transliterate_devanagari,
)


def test_normalize_language_maps_names_and_locales() -> None:
    assert normalize_language("English") == "en"
    assert normalize_language("English (US)") == "en"
    assert normalize_language("en_IN") == "en"
    assert normalize_language("Hindi") == "hi"
    assert normalize_language("hi-IN") == "hi"
    assert normalize_language("Hinglish") == "hi-latn"
    assert normalize_language("hi_Latn") == "hi-latn"
    assert normalize_language("Roman Hindi") == "hi-latn"
    assert normalize_language("Spanish") == "es"
    assert normalize_language("  ") is None
    assert normalize_language(None) is None
    assert language_label("hi") == "Hindi"
    assert language_label("hi-latn") == "Hinglish"
    assert language_label("en") == "English"
    assert language_label(None) == ""


def test_hindi_query_expansion_and_transliteration() -> None:
    assert has_devanagari("पढ़ाई") is True
    assert has_devanagari("padhai") is False
    assert transliterate_devanagari("नौकरी") == "naukri"
    assert "पढ़ाई" in token_variants("padhai")
    assert "पढ़ाई" in build_query("padhai")
    assert "नौकरी" in token_variants("job")
    expanded = expand_tokens(["padhai", "naukri"])
    assert "पढ़ाई" in expanded
    assert "नौकरी" in expanded
    assert split_words("Padhai, aur naukri!") == ["Padhai", "aur", "naukri"]


def test_fts_search_matches_hindi_transcript_from_hinglish_and_english() -> None:
    connection = connect(":memory:", load_vector_extension=False)
    connection.execute(
        "INSERT INTO reels(shortcode, url, title, transcript) "
        "VALUES ('HI', 'https://instagram.test/reel/HI', ?, ?)",
        (
            "पढ़ाई की योजना",
            "पढ़ाई और नौकरी के लिए मेहनत करो और पैसा कमाओ",
        ),
    )
    connection.commit()

    for query in ("padhai", "पढ़ाई", "naukri", "job", "पैसा"):
        rows = search(connection, query)
        assert rows, query
        assert rows[0]["shortcode"] == "HI"
