"""Free-text salary parser: '2,5 - 4 mln so'm' -> monthly min/max in UZS.

Steps: detect currency -> detect pay period -> extract numbers (with mln/ming
multipliers) -> convert to monthly UZS -> drop implausible values -> min/max.
"""
import re
from dataclasses import dataclass
from typing import Optional

from . import config
from .text_utils import PLACEHOLDERS, fix_text

# First matching currency wins; '$' etc. checked before the UZS fallback.
CURRENCY_PATTERNS = [
    ("USD", re.compile(r"\$|\busd\b|dollar|dollor|доллар")),
    ("EUR", re.compile(r"€|\beur\b|euro|yevro|\bevro")),
    ("RUB", re.compile(r"₽|\brub|rubl|рубл|\bруб")),
    ("KZT", re.compile(r"tenge|\bkzt\b|₸|тенге")),
    ("UZS", re.compile(r"(?<![a-z])so'?m|\bsum\b|\buzs\b|сум")),
]
PERIOD_PATTERNS = [
    ("hour", re.compile(r"soatiga|soatlik|hourly|per hour|/\s*(?:soat|hour)|в час")),
    ("day", re.compile(r"kunlik|kuniga|daily|per day|a day|/\s*(?:kun|day)|в день|за смену")),
    ("week", re.compile(r"haftalik|haftasiga|xaftalik|weekly|per week|в неделю")),
]
NEGOTIABLE = re.compile(
    r"kelish|negotia|discuss|suhbat|suxbat|interview|to be determined|by agreement"
    r"|договор|ishga qarab|ishiga qarab|daromad|natijaga|kpi asosida"
)
# A number is either thousands-grouped ("3 000 000", "2,500,000", "4000.000")
# or plain/decimal ("3000000", "2.5", "1,5").
NUMBER = re.compile(r"\d{1,3}(?: \d{3})+(?!\d)|\d+(?:[.,]\d{3})+(?!\d)|\d+(?:[.,]\d+)?")
GROUPED = re.compile(r"^\d+(?:[ .,]\d{3})+$")
MULTIPLIER = re.compile(r"\s*(mln|mil+i?on|mil+y?on|mlyon|млн|ming|thousand|тыс|k\b)")


@dataclass
class ParsedSalary:
    status: str                     # parsed | negotiable | missing | unparsed
    currency: Optional[str] = None
    period: Optional[str] = None
    min_uzs: Optional[float] = None
    max_uzs: Optional[float] = None


def _to_float(token: str) -> float:
    """'3.000.000' -> 3000000 ; '2,5' -> 2.5"""
    if GROUPED.match(token):
        return float(re.sub(r"[ .,]", "", token))
    return float(token.replace(",", "."))


def extract_numbers(text: str) -> list[float]:
    """All numbers in the text, with 'mln'/'ming' multipliers applied."""
    values, multiplied = [], []
    for m in NUMBER.finditer(text):
        value = _to_float(m.group())
        mult = MULTIPLIER.match(text, m.end())
        factor = 1
        if mult and value < 1000:  # "11.000.000 mln" is already a full number
            word = mult.group(1)
            factor = 1_000 if word in ("ming", "thousand", "тыс", "k") else 1_000_000
        values.append(value * factor)
        multiplied.append(factor)
    # "2 - 8 mln": the multiplier belongs to both ends of the range.
    top = max(multiplied, default=1)
    if top > 1:
        values = [v * top if f == 1 and v < 1000 else v for v, f in zip(values, multiplied)]
    return values


def detect(patterns, text: str, default=None):
    """Name of the first pattern that matches, else default."""
    return next((name for name, rx in patterns if rx.search(text)), default)


def parse_salary(raw, country_code: Optional[str] = None) -> ParsedSalary:
    """Parse one salary string. country_code helps when the currency word was lost."""
    text = fix_text(raw).lower()
    if text in PLACEHOLDERS:
        return ParsedSalary("missing")

    numbers = extract_numbers(text)
    period = detect(PERIOD_PATTERNS, text, default="month")
    # No currency word (often lost as '???') -> try the job country's currency, then UZS.
    explicit = detect(CURRENCY_PATTERNS, text)
    local = {"RU": "RUB", "KZ": "KZT"}.get(country_code or "", "UZS")
    candidates = [explicit] if explicit else list(dict.fromkeys([local, "UZS"]))

    for currency in candidates:
        factor = config.EXCHANGE_RATES_TO_UZS[currency] * config.PERIOD_TO_MONTHLY[period]
        # Keep only plausible monthly UZS amounts (drops ages "18-35", "50/50", "%"...).
        amounts = [v * factor for v in numbers]
        amounts = [a for a in amounts if config.SALARY_MIN_UZS <= a <= config.SALARY_MAX_UZS]
        if amounts:
            return ParsedSalary("parsed", currency, period, min(amounts), max(amounts))
    if NEGOTIABLE.search(text):
        return ParsedSalary("negotiable")
    return ParsedSalary("unparsed")  # e.g. Cyrillic lost as '????'
