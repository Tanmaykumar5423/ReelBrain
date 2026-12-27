"""Hindi/Hinglish query expansion helpers.

The FTS5 tokenizer indexes Devanagari and Latin text, but a Hinglish query
such as ``padhai`` does not match a Devanagari transcript without a little
help. This module keeps a small, dependency-free synonym/transliteration layer
so related queries can match each other in both directions.
"""

from __future__ import annotations

import re
import unicodedata

# Groups of equivalent words/spellings across Hindi, Hinglish, and English.
_SYNONYM_GROUPS: tuple[tuple[str, ...], ...] = (
    ("kaise", "kese", "कैसे", "कैसें"),
    ("kya", "kia", "क्या"),
    ("kyun", "kyon", "क्यों", "क्युं"),
    ("kaam", "kam", "काम"),
    ("paisa", "paise", "पैसा", "पैसे"),
    ("padhai", "padai", "पढ़ाई", "पढाई", "पढ़ाई"),
    ("naukri", "nokri", "नौकरी"),
    ("mehnat", "mehnat", "मेहनत"),
    ("zindagi", "jindagi", "ज़िंदगी", "जिंदगी"),
    ("khush", "khush", "खुश"),
    ("dost", "दोस्त"),
    ("ghar", "घर"),
    ("samay", "समय"),
    ("din", "दिन"),
    ("raat", "रात"),
    ("subah", "सुबह"),
    ("khana", "खाना"),
    ("pani", "paani", "पानी"),
    ("safal", "safalta", "सफल", "सफलता"),
    ("mehnat", "मेहनत"),
    ("himmat", "हिम्मत"),
    ("jeet", "जीत"),
    ("haar", "हार"),
    ("sapna", "सपना"),
    ("parivar", "परिवार"),
    ("seekh", "sikh", "सीख"),
    ("sikhao", "सिखाओ"),
    ("shuru", "शुरू"),
    ("khatam", "खत्म"),
    ("dhyan", "ध्यान"),
    ("mann", "मन"),
    ("man", "मन"),
    ("koshish", "कोशिश"),
    ("sawal", "सवाल"),
    ("jawab", "जवाब"),
    ("jankari", "जानकारी"),
    ("sarkari", "सरकारी"),
    ("exam", "परीक्षा"),
    ("pariksha", "परीक्षा"),
    ("job", "नौकरी"),
    ("paisa", "money", "पैसा"),
    ("health", "सेहत", "sehat"),
    ("sehat", "सेहत"),
    ("dawai", "दवाई"),
    ("bimari", "बीमारी"),
    ("khushboo", "खुशबू"),
)

_WORD_RE = re.compile(r"[^\w\u0900-\u097f]+", re.UNICODE)
_SYNONYMS: dict[str, tuple[str, ...]] = {}
for _group in _SYNONYM_GROUPS:
    _normalized = tuple(dict.fromkeys(item.strip() for item in _group if item.strip()))
    for _item in _normalized:
        _SYNONYMS[_item.lower()] = _normalized

# A compact Devanagari -> Latin transliteration for query expansion. This is
# deliberately approximate; it is used only as an extra optional search term.
_DEVANAGARI_LATIN = {
    "अ": "a",
    "आ": "aa",
    "इ": "i",
    "ई": "ee",
    "उ": "u",
    "ऊ": "oo",
    "ए": "e",
    "ऐ": "ai",
    "ओ": "o",
    "औ": "au",
    "क": "k",
    "ख": "kh",
    "ग": "g",
    "घ": "gh",
    "च": "ch",
    "छ": "chh",
    "ज": "j",
    "झ": "jh",
    "ट": "t",
    "ठ": "th",
    "ड": "d",
    "ढ": "dh",
    "ण": "n",
    "त": "t",
    "थ": "th",
    "द": "d",
    "ध": "dh",
    "न": "n",
    "प": "p",
    "फ": "ph",
    "ब": "b",
    "भ": "bh",
    "म": "m",
    "य": "y",
    "र": "r",
    "ल": "l",
    "व": "v",
    "श": "sh",
    "ष": "sh",
    "स": "s",
    "ह": "h",
    "ा": "a",
    "ि": "i",
    "ी": "i",
    "ु": "u",
    "ू": "u",
    "े": "e",
    "ै": "ai",
    "ो": "o",
    "ौ": "au",
    "ं": "n",
    "ँ": "n",
    "ः": "h",
    "्": "",
}

_DEVA_RE = re.compile(r"[\u0900-\u097f]")


def _strip_marks(text: str) -> str:
    decomposed = unicodedata.normalize("NFD", text)
    return "".join(
        character for character in decomposed if unicodedata.category(character) != "Mn"
    )


def transliterate_devanagari(token: str) -> str:
    """Return a rough Latin transliteration for a Devanagari word."""
    result = []
    for character in unicodedata.normalize("NFC", token):
        if character in _DEVANAGARI_LATIN:
            result.append(_DEVANAGARI_LATIN[character])
        elif character.isascii():
            result.append(character.lower())
    return "".join(result).strip()


def has_devanagari(text: str) -> bool:
    return bool(_DEVA_RE.search(text))


def token_variants(token: str) -> list[str]:
    """Return search variants for one query token (normalized, unique)."""
    original = token.strip()
    if not original:
        return []
    key = _strip_marks(original).lower()
    variants: list[str] = []

    def add(value: str) -> None:
        cleaned = value.strip()
        if cleaned and cleaned not in variants:
            variants.append(cleaned)

    add(original)
    add(key)
    for synonym in _SYNONYMS.get(original.lower(), ()) + _SYNONYMS.get(key, ()):
        add(synonym)
    if has_devanagari(original):
        roman = transliterate_devanagari(original)
        if roman:
            add(roman)
        for synonym in _SYNONYMS.get(_strip_marks(original).lower(), ()):
            add(synonym)
    else:
        # Also look up stripped-mark Devanagari dictionary keys.
        for group_key, group in _SYNONYMS.items():
            if _strip_marks(group_key).lower() == key:
                for synonym in group:
                    add(synonym)
    return variants


def expand_tokens(tokens: list[str]) -> list[str]:
    """Flatten token variants for a token list, preserving order."""
    expanded: list[str] = []
    for token in tokens:
        for variant in token_variants(token):
            if variant not in expanded:
                expanded.append(variant)
    return expanded


def split_words(text: str) -> list[str]:
    return [part for part in _WORD_RE.split(text) if part]
