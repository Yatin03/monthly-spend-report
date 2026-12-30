"""Date parsing for Indian statement formats. Day comes first."""

from __future__ import annotations

from datetime import date, datetime

_FORMATS = (
    "%d/%m/%Y",
    "%d-%m-%Y",
    "%d.%m.%Y",
    "%d.%m.%y",
    "%d/%m/%y",
    "%d-%m-%y",
    "%d %b %Y",
    "%d-%b-%Y",
    "%d-%b-%y",
    "%d %b %y",
    "%d %B %Y",
    "%Y-%m-%d",
)


class DateError(ValueError):
    """Raised when text is not a recognised date."""


def parse_date(text: str) -> date:
    value = " ".join(text.strip().split())
    for fmt in _FORMATS:
        try:
            return datetime.strptime(value, fmt).date()
        except ValueError:
            continue
    raise DateError(f"unrecognised date: {text!r}")
