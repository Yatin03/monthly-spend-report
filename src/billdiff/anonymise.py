"""Replace every personal value in a statement file with a fake one, keeping only its layout.

Kept: row and column counts, the header row, separators, date and amount shapes, the masked
card style (••1234 becomes ••7392), and bank jargon such as NEFT, IMPS, Dr and Cr, so the
parser still sees the layout it expects. Replaced: names, digits, merchant words, dates and
amounts. Nothing is written until the user has seen the preview.
"""

from __future__ import annotations

import csv
import io
import random
import re
from datetime import date, datetime, timedelta

from billdiff.core.dates import FORMATS
from billdiff.core.money import MoneyError, parse_amount
from billdiff.parsers import decode_text, guess_delimiter, read_rows
from billdiff.parsers.table import TableError, find_header_row

# Bank and card jargon: structure the parser needs, not personal data.
JARGON = {
    "NEFT",
    "IMPS",
    "RTGS",
    "UPI",
    "ATM",
    "WDL",
    "POS",
    "PMT",
    "CARD",
    "CC",
    "CR",
    "DR",
    "SALARY",
    "INT",
    "INTEREST",
    "CREDIT",
    "DEBIT",
    "PAYMENT",
    "RECEIVED",
    "THANK",
    "YOU",
    "REFUND",
    "REV",
    "REVERSAL",
    "CASHBACK",
    "FEE",
    "CHARGED",
    "GST",
    "EMI",
    "CONVERSION",
    "CONVERTED",
    "TO",
    "FROM",
    "ON",
    "OF",
    "QUARTERLY",
    "MARKUP",
    "FOREX",
    "LATE",
    "ANNUAL",
    "FINANCE",
    "BILL",
    "TOTAL",
    "BALANCE",
    "OPENING",
    "CLOSING",
}
_WORD = re.compile(r"[^\W\d_]+")  # letters in any script
_DIGIT = re.compile(r"\d")
_LETTERS = "ABCDEFGHJKLMNPQRSTUVWXYZ"


class AnonymiseError(ValueError):
    """The file cannot be read as a table, so it cannot be anonymised safely."""


def anonymise_file(filename: str, data: bytes, seed: int | None = None) -> str:
    """Return the fake version as CSV text. Only the recognised column-header row is kept:
    lines above it often hold the holder's name and address, so they are replaced too."""
    rows = read_rows(filename, data)
    delimiter = "," if filename.lower().endswith(".xlsx") else guess_delimiter(decode_text(data))
    if not rows:
        raise AnonymiseError("the file is empty")
    rnd = random.Random(seed)  # noqa: S311 - fake data, not security
    try:
        header = find_header_row(rows)
    except TableError:
        header = -1  # no recognised header: replace everything
    out = [
        row if n == header else [_fake_cell(c, rnd) if c.strip() else c for c in row]
        for n, row in enumerate(rows)
    ]
    buf = io.StringIO()
    csv.writer(buf, delimiter=delimiter, lineterminator="\n").writerows(out)
    return buf.getvalue()


def _fake_cell(cell: str, rnd: random.Random) -> str:
    text = " ".join(cell.split())
    for fmt in FORMATS:
        try:
            datetime.strptime(text, fmt)
        except ValueError:
            continue
        fake = date(2000, 1, 1) + timedelta(days=rnd.randint(0, 36 * 365))
        return fake.strftime(fmt)
    if _looks_like_amount(text):
        return _fake_digits(text, rnd)
    return _DIGIT.sub(
        lambda _: str(rnd.randint(0, 9)), _WORD.sub(lambda m: _fake_word(m, rnd), cell)
    )


def _looks_like_amount(text: str) -> bool:
    if not any(ch.isdigit() for ch in text):
        return False
    try:
        parse_amount(text)
    except MoneyError:
        return False
    return True


def _fake_digits(text: str, rnd: random.Random) -> str:
    """New digits in the same places, so commas, decimals and signs keep their shape."""
    first = _DIGIT.search(text)
    lead = first.start() if first else -1
    return _DIGIT.sub(lambda m: str(rnd.randint(1 if m.start() == lead else 0, 9)), text)


def _fake_word(match: re.Match[str], rnd: random.Random) -> str:
    word = match.group(0)
    if word.upper() in JARGON:
        return word
    return "".join(rnd.choice(_LETTERS) for _ in word)


def preview(text: str, lines: int = 8) -> str:
    return "\n".join(text.splitlines()[:lines])
