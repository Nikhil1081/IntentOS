"""Find a date and time in plain English."""

from __future__ import annotations

import re
from datetime import datetime, timedelta

_DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
_MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
_MONTH = r"(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*"
NUMBERS = {w: i for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve".split())} | {"a": 1, "an": 1}
_NUM = r"(\d+|an?|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)"


def number(text: str) -> int:
    return int(text) if text.isdigit() else NUMBERS[text.lower()]


def find_time(text: str, at: datetime) -> tuple[str, datetime | None, str | None]:
    """Returns (text without the time, when, an assumption that was made)."""
    rest = text

    def take(rx: str) -> re.Match | None:
        nonlocal rest
        m = re.search(rx, rest, re.I)
        if m:
            rest = (rest[: m.start()] + " " + rest[m.end():])
        return m

    if m := take(rf"\bin {_NUM} (minute|min|hour|day|week)s?\b"):
        unit = {"minute": "minutes", "min": "minutes", "hour": "hours", "day": "days", "week": "weeks"}[m[2].lower()]
        return _tidy(rest), at + timedelta(**{unit: number(m[1])}), None
    day = None
    if m := take(r"\b(today|tonight|tomorrow)\b"):
        day = at + timedelta(days=m[1].lower() == "tomorrow")
    elif m := take(rf"\b(?:on |next |this )*({'|'.join(_DAYS)})\b"):
        ahead = (_DAYS.index(m[1].lower()) - at.weekday()) % 7 or 7
        day = at + timedelta(days=ahead)
    elif take(r"\bnext week\b"):
        day = at + timedelta(days=7)
    elif m := take(rf"\b(?:on )?(?:the )?(\d{{1,2}})(?:st|nd|rd|th)?(?: of)? {_MONTH}(?: (\d{{4}}))?\b"):
        day = _date(at, int(m[1]), m[2], m[3])
    elif m := take(rf"\b(?:on )?{_MONTH} (\d{{1,2}})(?:st|nd|rd|th)?(?:,? (\d{{4}}))?\b"):
        day = _date(at, int(m[2]), m[1], m[3])
    clock = None
    if m := take(r"\b(?:at |by |around )?(\d{1,2})(?::(\d{2}))? ?(am|pm|a\.m\.|p\.m\.)(?!\w)"):
        h = int(m[1]) % 12 + 12 * m[3].lower().startswith("p")
        clock = (h, int(m[2] or 0)) if int(m[1]) <= 12 and int(m[2] or 0) < 60 else None
    elif m := take(r"\b(?:at |by |around )?([01]?\d|2[0-3]):([0-5]\d)\b"):
        clock = (int(m[1]), int(m[2]))
    elif m := take(r"\b(?:at |by )?(noon|midday|midnight)\b"):
        clock = (0 if m[1].lower() == "midnight" else 12, 0)
    elif m := take(r"\b(?:in the )?(morning|afternoon|evening)\b"):
        clock = ({"morning": 9, "afternoon": 14, "evening": 18}[m[1].lower()], 0)
    elif m := take(r"\bat (\d{1,2})\b"):
        h = int(m[1])
        clock = (h + 12 if 1 <= h <= 7 else h, 0) if h < 24 else None
    if day is None and clock is None:
        return _tidy(text), None, None
    note = None
    if clock is None:
        clock = (20, 0) if re.search(r"\btonight\b", text, re.I) else (9, 0)
        note = f"No time was given, so {clock[0]:02d}:00 is used."
    due = (day or at).replace(hour=clock[0], minute=clock[1], second=0, microsecond=0)
    if day is None and due <= at:
        due += timedelta(days=1)
    return _tidy(rest), due, note


def _date(at: datetime, day: int, month: str, year: str | None) -> datetime:
    try:
        d = at.replace(year=int(year) if year else at.year, month=_MONTHS.index(month[:3].lower()) + 1, day=day)
    except ValueError as e:
        raise ValueError("That date does not exist.") from e
    return d.replace(year=at.year + 1) if not year and d.date() < at.date() else d


def _tidy(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip(" ,.")
