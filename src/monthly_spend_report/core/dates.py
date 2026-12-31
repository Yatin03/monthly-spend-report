"""Date parsing for Indian statement formats. Day comes first."""

from __future__ import annotations

import re
from datetime import date, datetime

FORMATS = (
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
    "%b %d %Y",
    "%B %d %Y",
)

_GLUED = re.compile(r"(\d{1,2})([A-Z]{3,9})(\d{4}|\d{2})", re.IGNORECASE)  # 26Mar2026
_TIME = re.compile(r"[ T]\d{1,2}:\d{2}(:\d{2})?( ?[AP]M)?$", re.IGNORECASE)


class DateError(ValueError):
    """Raised when text is not a recognised date."""


def parse_date(text: str) -> date:
    value = _TIME.sub("", " ".join(re.sub("[,'’]", " ", text).split()))
    if glued := _GLUED.fullmatch(value):
        value = " ".join(glued.groups())
    for fmt in FORMATS:
        try:
            return datetime.strptime(value, fmt).date()
        except ValueError:
            continue
    raise DateError(f"unrecognised date: {text!r}")
