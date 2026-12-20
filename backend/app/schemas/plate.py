"""Shared Egyptian license plate normalisation and validation (P005, tdrs/T007)."""

import re

from app.schemas.base import strip_bidi_overrides

_WHITESPACE_RE = re.compile(r"\s+")

_PLATE_TRANSLATION_TABLE = str.maketrans(
    {
        # Arabic-Indic digits -> Western digits
        "٠": "0",
        "١": "1",
        "٢": "2",
        "٣": "3",
        "٤": "4",
        "٥": "5",
        "٦": "6",
        "٧": "7",
        "٨": "8",
        "٩": "9",
        # Arabic letter variants -> canonical form
        "أ": "ا",
        "إ": "ا",
        "آ": "ا",
        "ي": "ى",
        "ة": "ه",
    }
)

# Explicit Arabic-letter allowlist (never broad [\u0600-\u06FF]) so tashkeel, tatweel,
# hamza-only variants, and punctuation are strictly rejected (tasks/T005, P005 rule 1).
EGYPTIAN_PLATE_RE = re.compile(r"^[ابتثجحخدذرزسشصضطظعغفقكلمنهوى]{1,3}[0-9]{1,4}$")


def normalize_plate(raw: str) -> str:
    """Normalise an Egyptian plate string without throwing (safe for partial search queries).

    Strips Unicode Bidi overrides and all whitespace, converts Arabic-Indic digits (٠-٩)
    to Western (0-9), and unifies Arabic letter variants (أ/إ/آ -> ا, ي -> ى, ة -> ه).
    """
    cleaned = str(strip_bidi_overrides(raw))
    compact = _WHITESPACE_RE.sub("", cleaned)
    return compact.translate(_PLATE_TRANSLATION_TABLE)


def validate_egyptian_plate(raw: str) -> str:
    """Normalise and strictly validate an Egyptian license plate on save."""
    normalized = normalize_plate(raw)
    if not EGYPTIAN_PLATE_RE.fullmatch(normalized):
        raise ValueError(
            "Enter a valid Egyptian plate: 1 to 3 Arabic letters followed by 1 to 4 digits"
        )
    return normalized
