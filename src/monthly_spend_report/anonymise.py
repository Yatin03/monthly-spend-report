"""Replace every personal value in a statement file with a fake one, keeping only its layout.

Kept: row and column counts, the header row, separators, date and amount shapes, the masked
card style (••1234 becomes ••7392), and bank jargon such as NEFT, IMPS, Dr and Cr, so the
parser still sees the layout it expects. Replaced: names, digits, merchant words, dates and
amounts. Nothing is written until the user has seen the preview.

A PDF is rebuilt from nothing but its words and their positions. Pictures, drawings, links and
metadata are left out: logos, signatures, barcodes and QR codes can all identify someone.
"""

from __future__ import annotations

import csv
import io
import random
import re
from collections.abc import Collection
from dataclasses import replace
from datetime import date, datetime, timedelta

from monthly_spend_report.core.dates import FORMATS
from monthly_spend_report.core.money import MoneyError, parse_amount
from monthly_spend_report.fakepdf import write_pdf
from monthly_spend_report.parsers import decode_text, guess_delimiter, read_rows
from monthly_spend_report.parsers.pdf import Page, lines, read_pages
from monthly_spend_report.parsers.table import TableError, find_header_row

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
# Labels a PDF parser has to find. A PDF has no header row to keep whole, so these are kept
# one by one. Only words that are not also names: "Branch" and "Page" are left out.
LABELS = frozenset(
    """
    ACCOUNT ACCRUED AMOUNT AMT AVAILABLE BILLING BROUGHT CARRIED CHARGES CHEQUE CHQ CREDITS
    CURRENT CUSTOMER CYCLE DATE DEBITS DEPOSIT DEPOSITS DESCRIPTION DETAILS DOMESTIC DUE FEES
    FORWARD GENERATED INR INTERNATIONAL LIMIT MINIMUM NARRATION NO NUMBER OUTSTANDING
    PARTICULARS PAYABLE PAYMENTS PERIOD POINTS POSTING PREVIOUS PURCHASE PURCHASES REF REFERENCE
    REWARD RS SERIAL STATEMENT SUMMARY TOTALS TRANSACTION TRANSACTIONS TXN VALUE WITHDRAWAL
    WITHDRAWALS
    """.split()
)
_WORD = re.compile(r"[^\W\d_]+")  # letters in any script
_DIGIT = re.compile(r"\d")
_LETTERS = "ABCDEFGHJKLMNPQRSTUVWXYZ"
_MONTH = (
    "(?:JAN(?:UARY)?|FEB(?:RUARY)?|MAR(?:CH)?|APR(?:IL)?|MAY|JUNE?|JULY?|AUG(?:UST)?"
    "|SEPT?(?:EMBER)?|OCT(?:OBER)?|NOV(?:EMBER)?|DEC(?:EMBER)?)"
)
_PDF_DATE = re.compile(
    r"(?<!\d)(?:"
    r"(?P<y1>\d{4})[-/.](?P<m1>\d{2})[-/.](?P<d1>\d{2})"
    r"|(?P<d2>\d{1,2})(?:[-/.]|\s)(?P<m2>\d{1,2})(?:[-/.]|\s)(?P<y2>\d{4}|\d{2})"
    rf"|(?P<d3>\d{{1,2}})[-/.\s]?(?P<n3>{_MONTH})(?:[-/.,'\s]{{0,2}}(?P<y3>\d{{4}}|\d{{2}}))?"
    rf"|\b(?P<n4>{_MONTH})\s(?P<d4>\d{{1,2}})(?:,?\s(?P<y4>\d{{4}}))?"
    r")(?![\dA-Z])",
    re.IGNORECASE,
)
_ODD = re.compile(r"[^ -~₹•–—]")  # accents and vowel signs would survive a letter swap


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


def anonymise_pdf(data: bytes, password: str = "", seed: int | None = None) -> bytes:
    rnd = random.Random(seed)  # noqa: S311 - fake data, not security
    fake = []
    for page in read_pages(data, password):
        words = []
        for line in lines(page.words):
            # Whitespace is never changed, so the new words match the old ones one to one.
            texts = _fake_line(" ".join(w.text for w in line), rnd).split(" ")
            words += [replace(w, text=t) for w, t in zip(line, texts, strict=True)]
        fake.append(Page(page.width, page.height, words))
    return write_pdf(fake)


def pdf_text(data: bytes) -> str:
    """The text of a PDF line by line, for showing it."""
    return "\n\n".join(
        "\n".join("  ".join(w.text for w in line) for line in lines(page.words))
        for page in read_pages(data)
    )


def _fake_line(text: str, rnd: random.Random) -> str:
    out, done = "", 0
    for found in _PDF_DATE.finditer(text):
        out += _fake_tokens(text[done : found.start()], rnd) + _fake_date(found, rnd)
        done = found.end()
    return out + _fake_tokens(text[done:], rnd)


def _fake_tokens(text: str, rnd: random.Random) -> str:
    def fake(token: re.Match[str]) -> str:
        word = token.group()
        if _looks_like_amount(word):
            return _fake_digits(word, rnd)
        word = _WORD.sub(lambda m: _fake_word(m, rnd, JARGON | LABELS), word)
        return _ODD.sub("?", _DIGIT.sub(lambda _: str(rnd.randint(0, 9)), word))

    return re.sub(r"\S+", fake, text)


def _fake_date(found: re.Match[str], rnd: random.Random) -> str:
    """A real calendar date in the same shape, so the parser under test can read it."""
    text, start = found.group(), found.start()
    day = date(2000, 1, 1) + timedelta(days=rnd.randint(0, 36 * 365))
    for name, value in sorted(found.groupdict().items(), key=lambda kv: -found.start(kv[0])):
        if value is None:
            continue
        if name[0] == "n":
            new = day.strftime("%b" if len(value) <= 4 else "%B")
            new = new.upper() if value.isupper() else new.lower() if value.islower() else new
        else:
            number = {"d": day.day, "m": day.month, "y": day.year}[name[0]]
            new = str(number).zfill(len(value))[-max(len(value), 2) :]
        text = text[: found.start(name) - start] + new + text[found.end(name) - start :]
    return text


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


def _fake_word(match: re.Match[str], rnd: random.Random, keep: Collection[str] = JARGON) -> str:
    word = match.group(0)
    if word.upper() in keep:
        return word
    return "".join(rnd.choice(_LETTERS) for _ in word)


def preview(text: str, lines: int = 8) -> str:
    return "\n".join(text.splitlines()[:lines])
