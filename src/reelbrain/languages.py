"""Normalized language metadata helpers."""

from __future__ import annotations

import re

_LANGUAGE_NAMES = {
    "english": "en",
    "hindi": "hi",
    "hinglish": "hi-latn",
    "english (us)": "en",
    "english (uk)": "en",
    "english (india)": "en",
    "hindi (india)": "hi",
    "eng": "en",
    "hin": "hi",
    "en-us": "en",
    "en-gb": "en",
    "en-in": "en",
    "hi-in": "hi",
    "hi-en": "hi-latn",
    "roman hindi": "hi-latn",
    "spanish": "es",
    "french": "fr",
    "german": "de",
    "arabic": "ar",
    "chinese": "zh",
    "japanese": "ja",
    "korean": "ko",
    "portuguese": "pt",
    "russian": "ru",
    "tamil": "ta",
    "telugu": "te",
    "bengali": "bn",
    "marathi": "mr",
    "gujarati": "gu",
    "kannada": "kn",
    "malayalam": "ml",
    "punjabi": "pa",
    "urdu": "ur",
    "odia": "or",
    "assamese": "as",
    "nepali": "ne",
    "sinhala": "si",
}

_LANGUAGE_LABELS = {
    "en": "English",
    "hi": "Hindi",
    "hi-latn": "Hinglish",
    "es": "Spanish",
    "fr": "French",
    "de": "German",
    "ar": "Arabic",
    "zh": "Chinese",
    "ja": "Japanese",
    "ko": "Korean",
    "pt": "Portuguese",
    "ru": "Russian",
    "ta": "Tamil",
    "te": "Telugu",
    "bn": "Bengali",
    "mr": "Marathi",
    "gu": "Gujarati",
    "kn": "Kannada",
    "ml": "Malayalam",
    "pa": "Punjabi",
    "ur": "Urdu",
    "or": "Odia",
    "as": "Assamese",
    "ne": "Nepali",
    "si": "Sinhala",
}

_CLEAN_RE = re.compile(r"[^a-z0-9-]+")


def normalize_language(value: object) -> str | None:
    """Normalize language names and locale tags to compact codes.

    Examples: ``English`` -> ``en``, ``Hindi`` -> ``hi``,
    ``Hinglish`` / ``hi_IN``-style Latin Hindi -> ``hi-latn``.
    """
    if value is None:
        return None
    text = str(value).strip().lower().replace("_", "-")
    if not text:
        return None
    if text in _LANGUAGE_NAMES:
        return _LANGUAGE_NAMES[text]
    if text.startswith("hi-") and any(
        marker in text for marker in ("latn", "en", "roman")
    ):
        return "hi-latn"
    primary = text.split("-", 1)[0]
    if primary in _LANGUAGE_NAMES:
        return _LANGUAGE_NAMES[primary]
    if len(primary) == 2 and primary.isalpha():
        return primary
    cleaned = _CLEAN_RE.sub("", text).strip("-")
    if not cleaned:
        return None
    if cleaned in _LANGUAGE_NAMES:
        return _LANGUAGE_NAMES[cleaned]
    return cleaned[:16] or None


def language_label(code: object) -> str:
    """Return a human-readable label for a normalized language code."""
    if code is None:
        return ""
    normalized = normalize_language(code)
    if normalized is None:
        return ""
    return _LANGUAGE_LABELS.get(normalized, normalized)
