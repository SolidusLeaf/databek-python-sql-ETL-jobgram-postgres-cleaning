"""Generic text-cleaning helpers shared by all transforms."""
import html
import re
import unicodedata

# Mojibake repair: source bytes (cp1252 / Uzbek Cyrillic) were wrongly decoded as cp437.
# Mapping found by profiling the data (e.g. "soÆm" -> "so'm", "2.5û3.5" -> "2.5-3.5").
MOJIBAKE_MAP = {
    "Æ": "'", "æ": "'",                       # ’ ‘  (0x92 / 0x91)
    "≥": "o'", "≤": "o'", "⌡": "o'", "⌠": "o'", "÷": "o'",   # ў -> o'
    "╥": "O'", "╒": "O'", "╓": "O'", "╙": "O'",              # Ў -> O'
    "û": "-", "ù": "-",                       # – —  (0x96 / 0x97)
    "Ç": "€",                                 # 0x80
    "á": " ",                                 # 0xA0 non-breaking space
}
APOSTROPHES = re.compile(r"[`´‘’ʻʼ\u202e]|&#0?39;?")
# A '?' squeezed between Latin letters was an apostrophe: "O?zbekiston" -> "O'zbekiston".
QMARK_IN_WORD = re.compile(r"(?<=[A-Za-z])\?(?=[A-Za-z])")

# Values that mean "no data" in any column.
PLACEHOLDERS = {"", "n/a", "na", "null", "none", "nan", "-", "--", "not specified",
                "not defined", "unknown", "noma'lum", "belgilanmagan", "various"}


def fix_text(value) -> str:
    """Repair mojibake, unify apostrophes and whitespace. Always returns a str."""
    if value is None:
        return ""
    text = unicodedata.normalize("NFKC", html.unescape(str(value)))  # &#39; -> '
    for bad, good in MOJIBAKE_MAP.items():
        text = text.replace(bad, good)
    text = APOSTROPHES.sub("'", text)
    text = QMARK_IN_WORD.sub("'", text)
    return re.sub(r"\s+", " ", text).strip()


def is_corrupted(text: str) -> bool:
    """True when most of the text is '?' (Cyrillic lost in export, unrecoverable)."""
    qmarks = text.count("?")
    letters = sum(ch.isalnum() for ch in text)
    return qmarks > 0 and qmarks >= letters


def clean_text(value):
    """Fixed text, or None when the value is a placeholder or corrupted."""
    text = fix_text(value)
    if text.lower() in PLACEHOLDERS or is_corrupted(text):
        return None
    return text


def normalize_key(text: str) -> str:
    """Comparison key: case-insensitive, no edge punctuation ("Python." == "python")."""
    key = fix_text(text).casefold()
    key = re.sub(r"^(?:[-–•*#]+|\d{1,2}[.)])\s*", "", key)  # list bullets: "- ", "1) "
    key = re.sub(r"[\s.,;:!\-–]+$", "", key)                # trailing punctuation
    return re.sub(r"\s+", " ", key).strip()
