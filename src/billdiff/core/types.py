"""Plain data shared by core, parsers, store and web. No behaviour beyond derived keys."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from enum import StrEnum

_WS = re.compile(r"\s+")
_LONG_NUMBER = re.compile(r"(?<!\d)(?:\d[ -]?){8,}\d(?!\d)")
_MASKED = re.compile(
    r"[•*]{2,24}[ -]?\d+"  # ••1234
    r"|(?<![A-Za-z])[\dXx*•]{4}(?:[ -][\dXx*•]{4}){2,3}(?![A-Za-z\d])"  # 4321 56XX XXXX 1234
    r"|(?<![A-Za-z])\d{0,16}[Xx*•]{2,24}[ -]?\d{2,}"  # XX1234, 4321XXXXXXXX1234
)
_NAMED = re.compile(
    r"\b(A/?C|ACCT|ACCOUNT|CARD|ENDING(?: IN| WITH)?)(\W{0,3}(?:NO\b|NUMBER\b)?\W{0,3})\d{4}\b",
    re.IGNORECASE,
)


class AccountKind(StrEnum):
    BANK = "bank"
    CARD = "card"


@dataclass(frozen=True, slots=True)
class Txn:
    """One ledger line. amount is signed INR: negative = money out."""

    txn_date: date
    description: str
    amount: Decimal
    account: str = ""  # account label, used for transfer and overlap matching
    currency: str = "INR"
    id: int | None = None
    category: str = "Uncategorised"
    transfer_group: str | None = None
    note: str = ""

    @property
    def dedupe_key(self) -> tuple[date, Decimal, str]:
        return (self.txn_date, self.amount, normalise_description(self.description))


@dataclass(frozen=True, slots=True)
class Period:
    start: date
    end: date

    def intersect(self, other: Period) -> Period | None:
        start, end = max(self.start, other.start), min(self.end, other.end)
        return Period(start, end) if start <= end else None


@dataclass(frozen=True, slots=True)
class Reconciliation:
    expected: Decimal
    stated: Decimal | None
    reason: str = ""  # why it could not be checked, when stated is None

    @property
    def gap(self) -> Decimal | None:
        return None if self.stated is None else self.stated - self.expected

    @property
    def verified(self) -> bool:
        return self.stated is not None and self.gap == 0


@dataclass(slots=True)
class ParsedStatement:
    account_label: str
    kind: AccountKind
    last4: str  # "" when the file does not say
    period: Period
    txns: list[Txn] = field(default_factory=list)
    opening: Decimal | None = None  # printed balances, for bank reconciliation
    closing: Decimal | None = None
    mapping: dict[str, str] = field(default_factory=dict)  # column roles used, for review
    signature: str = ""  # header fingerprint, keys the remembered mapping
    headers: list[str] = field(default_factory=list)
    skipped_rows: int = 0  # non-blank lines without a date, such as totals and footers
    previous_due: Decimal | None = None  # printed on a card statement
    total_due: Decimal | None = None
    due_date: date | None = None


def mask_long_numbers(text: str) -> str:
    """Keep only the last 4 digits of anything long enough to be an account, card or phone."""
    return _LONG_NUMBER.sub(lambda m: "••" + re.sub(r"\D", "", m.group())[-4:], text)


def hide_numbers(text: str) -> str:
    """For showing: no part of an account, card or phone number, not even the last 4 digits.

    The ledger keeps the stored text, because finding overlapping rows depends on it.
    """
    hidden = _NAMED.sub(r"\1", _MASKED.sub("", mask_long_numbers(text)))
    if hidden == text:
        return text  # untouched, so a column name still matches its file
    hidden = re.sub(r"\s*([/|_-])(?:\s*\1)+\s*", r"\1", _WS.sub(" ", hidden))
    return hidden.strip(" /|_-:") or "Number hidden"


def normalise_description(text: str) -> str:
    return _WS.sub(" ", text).strip().upper()
