"""Work out whose statement this is from its own words: bank, type, number, dates and dues.

Only lines that are not transactions are read, because a narration often names another bank.
Every answer is shown on the review screen, where the user can correct it.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Iterator
from datetime import date, timedelta
from decimal import Decimal
from typing import TypeVar

from monthly_spend_report.core.dates import DateError, parse_date
from monthly_spend_report.core.money import parse_amount
from monthly_spend_report.core.types import AccountKind, Period

Rows = list[list[str]]
T = TypeVar("T")

# (name shown, how statements and file names write it, first four letters of its IFSC codes)
BANKS: tuple[tuple[str, str, str], ...] = (
    ("IDFC FIRST Bank", r"IDFC", "IDFB"),
    ("HDFC Bank", r"HDFC", "HDFC"),
    ("ICICI Bank", r"ICICI", "ICIC"),
    ("SBI", r"STATE\s*BANK\s*OF\s*INDIA|SBI", "SBIN"),
    ("Axis Bank", r"AXIS\s*BANK|AXIS", "UTIB"),
    ("Kotak Mahindra Bank", r"KOTAK", "KKBK"),
    ("IndusInd Bank", r"INDUS\s*IND", "INDB"),
    ("YES Bank", r"YES\s*BANK", "YESB"),
    ("RBL Bank", r"RBL", "RATN"),
    ("Federal Bank", r"FEDERAL\s*BANK", "FDRL"),
    ("AU Small Finance Bank", r"AU\s*(?:SMALL|BANK|SFB)", "AUBL"),
    ("Bank of Baroda", r"BANK\s*OF\s*BARODA", "BARB"),
    ("Punjab National Bank", r"PUNJAB\s*NATIONAL|PNB", "PUNB"),
    ("Canara Bank", r"CANARA", "CNRB"),
    ("Union Bank of India", r"UNION\s*BANK", "UBIN"),
    ("Central Bank of India", r"CENTRAL\s*BANK\s*OF\s*INDIA", "CBIN"),
    ("Bank of India", r"(?<!RESERVE )BANK\s*OF\s*INDIA", "BKID"),
    ("South Indian Bank", r"SOUTH\s*INDIAN\s*BANK", "SIBL"),
    ("Indian Bank", r"INDIAN\s*BANK", "IDIB"),
    ("Indian Overseas Bank", r"INDIAN\s*OVERSEAS", "IOBA"),
    ("IDBI Bank", r"IDBI", "IBKL"),
    ("UCO Bank", r"UCO\s*BANK", "UCBA"),
    ("Karnataka Bank", r"KARNATAKA\s*BANK", "KARB"),
    ("Bandhan Bank", r"BANDHAN", "BDBL"),
    ("DBS Bank", r"DBS", "DBSS"),
    ("HSBC", r"HSBC", "HSBC"),
    ("Standard Chartered", r"STANDARD\s*CHARTERED", "SCBL"),
    ("American Express", r"AMERICAN\s*EXPRESS|AMEX", ""),
)
_CARD_WORDS = re.compile(
    r"CREDIT\s*CARD|CARD\s*(?:NO|NUMBER|STATEMENT)|CREDIT\s*LIMIT"
    r"|(?:MINIMUM|TOTAL)\s*(?:AMOUNT|PAYMENT)\s*DUE",
    re.IGNORECASE,
)
_ACCOUNT_NUMBER = re.compile(
    r"\b(?:A/?C|ACCT|ACCOUNT|CARD)\b\.?\s*(?:(?:NO|NUMBER|NUM)\b)?", re.IGNORECASE
)
_NUMBER = re.compile(
    r"[^\w*•]*([\dX*•]{8,20}(?![\dX*•])|[\dX*•]{4}(?:[ -][\dX*•]{4}){2,3}|[X*•]{2,}[ -]?\d{4})\b",
    re.IGNORECASE,
)
_TIMESTAMP = re.compile(r"20\d\d(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])")
_DATE = (
    r"(?:\d{4}-\d{2}-\d{2}|\d{1,2}[-/. ](?:\d{1,2}|[A-Z]{3,9})[-/., ]{1,2}\d{2,4}"
    r"|\d{1,2}[A-Z]{3,9}\d{4}"
    r"|[A-Z]{3,9} \d{1,2}, ?\d{4})"
)
_RANGE = re.compile(
    rf"({_DATE})\s*(?:to|till|until|and|[-–—])(?:\s+date)?\s*:?\s*({_DATE})", re.IGNORECASE
)
_AMOUNT = re.compile(r"[^\w-]*(?:rs\.?|inr)?[^\w-]*(-?[\d,]*\d\.\d{2})\s*(cr|dr)?\b", re.IGNORECASE)
_NO_VALUE = re.compile(r"(?:\W|_|rs|inr|in)*", re.IGNORECASE)
_TOTAL_DUE = re.compile(r"TOTAL\s*(?:AMOUNT|PAYMENT)?\s*(?:DUES?|PAYABLE)", re.IGNORECASE)
_PREVIOUS_DUE = re.compile(
    r"PREVIOUS\s*(?:STATEMENT\s*)?(?:BALANCE|DUES?|OUTSTANDING)|OPENING\s*BALANCE", re.IGNORECASE
)
_DUE_DATE = re.compile(r"DUE\s*DATE", re.IGNORECASE)
_OPENING = re.compile(r"OPENING\s*BAL(?:ANCE)?", re.IGNORECASE)
_CLOSING = re.compile(r"CLOSING\s*BAL(?:ANCE)?", re.IGNORECASE)
LONGEST = 500  # characters read from one line; files are untrusted
MAX_QUIET = timedelta(days=366)  # a printed period this much wider than its rows is something else


def _text(rows: Iterable[list[str]]) -> list[str]:
    return [" ".join(" ".join(row)[:LONGEST].split()) for row in rows]


def find_bank(filename: str, above: Rows, below: Rows) -> str:
    """The bank's name, or "" when nothing in the file says."""
    top, bottom = "\n".join(_text(above)).upper(), "\n".join(_text(below)).upper()
    for text in (top, bottom):
        for code in re.findall(r"IFSC[^\n]{0,20}?\b([A-Z]{4})0[A-Z0-9]{6}\b", text):
            for name, _, prefix in BANKS:
                if code == prefix:
                    return name
    for text in (re.sub(r"[^A-Z]+", " ", filename.upper()), top, bottom):
        found = [
            (m.start(), name)
            for name, pattern, _ in BANKS
            if (m := re.search(rf"(?<![A-Z])(?:{pattern})", text))
        ]
        if found:
            return min(found)[1]
    return ""


def find_kind(filename: str, above: Rows, roles: Iterable[str]) -> AccountKind | None:
    """None when the file does not say. The user is asked then: it decides who owes whom."""
    if "balance" in roles:
        return AccountKind.BANK
    if _CARD_WORDS.search("\n".join([re.sub(r"[\W_]+", " ", filename), *_text(above)])):
        return AccountKind.CARD
    return AccountKind.BANK if {"debit", "credit"} <= set(roles) else None


def default_name(bank: str, kind: AccountKind) -> str:
    if kind == AccountKind.CARD:
        return f"{bank.removesuffix(' Bank')} credit card" if bank else "Credit card"
    return bank or "Bank account"


def find_last4(filename: str, above: Rows) -> str:
    """Tells two accounts at one bank apart. Kept in the encrypted ledger and never shown."""

    def number(text: str) -> str | None:
        m = _NUMBER.match(text)
        return m.group(1)[-4:] if m and re.fullmatch(r"\d{4}", m.group(1)[-4:]) else None

    if found := _value(above, _ACCOUNT_NUMBER, number):
        return found
    for run in re.findall(r"(?<!\d)\d{9,18}(?!\d)|(?<=[X*•]{2})\d{4}(?!\d)", filename.upper()):
        if not _TIMESTAMP.match(run):
            return str(run[-4:])
    return ""


def find_period(rows: Rows, span: Period) -> Period | None:
    """The printed statement period. It has to hold every row, and not be a card's validity."""
    for p in _ranges(rows):
        if (
            span.start - MAX_QUIET <= p.start <= span.start
            and span.end <= p.end <= span.end + MAX_QUIET
        ):
            return p
    return None


def billing_period(rows: Rows) -> Period | None:
    """The first printed range as long as a card's month, for rows that leave out the year."""
    return next((p for p in _ranges(rows) if 20 <= (p.end - p.start).days <= 45), None)


def _ranges(rows: Rows) -> Iterator[Period]:
    for text in _text(rows):
        for first, last in _RANGE.findall(text):
            start, end = _day(first), _day(last)
            if start and end and start <= end:
                yield Period(start, end)


def find_dues(rows: Rows) -> tuple[Decimal | None, Decimal | None, date | None]:
    """(previous due, total due, due date) as printed on a card statement."""

    def leading_day(text: str) -> date | None:
        m = re.match(rf"\W*({_DATE})", text, re.IGNORECASE)
        return _day(m.group(1)) if m else None

    return (
        _value(rows, _PREVIOUS_DUE, _owed),
        _value(rows, _TOTAL_DUE, _owed),
        _value(rows, _DUE_DATE, leading_day),
    )


def find_balances(rows: Rows) -> tuple[Decimal | None, Decimal | None]:
    """(opening, closing) printed outside the table: they show when an end row was missed."""
    return _value(rows, _OPENING, _held), _value(rows[::-1], _CLOSING, _held, below=-1)


def _held(text: str) -> Decimal | None:
    """A bank balance: Dr is overdrawn."""
    m = _AMOUNT.match(text)
    return parse_amount(m.group(1) + (m.group(2) or "")) if m else None


def _owed(text: str) -> Decimal | None:
    """A card due: Dr or no sign is owed to the bank, Cr was paid in advance."""
    m = _AMOUNT.match(text)
    return (
        abs(parse_amount(m.group(1))) * (-1 if (m.group(2) or "").lower() == "cr" else 1)
        if m
        else None
    )


def _day(text: str) -> date | None:
    try:
        return parse_date(re.sub(r"[,\s]+", " ", text))
    except DateError:
        return None


def _value(
    rows: Rows, label: re.Pattern[str], read: Callable[[str], T | None], below: int = 1
) -> T | None:
    """The value printed after a label, in the next cell, or in the cell under it."""
    for i, row in enumerate(rows):
        for j, cell in enumerate(row):
            for m in label.finditer(cell[:LONGEST]):
                rest = cell[m.end() : LONGEST]
                places = [rest]
                if _NO_VALUE.fullmatch(rest):
                    places += [c for c in row[j + 1 :] if c.strip()][:1]
                    under = rows[i + below] if 0 <= i + below < len(rows) else []
                    places += under[j : j + 1]
                for place in places:
                    if (value := read(place[:LONGEST])) is not None:
                        return value
    return None
