"""Plain data shared by core, parsers, store and web. No behaviour beyond derived keys."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from enum import StrEnum

_WS = re.compile(r"\s+")
_LONG_NUMBER = re.compile(r"(?<!\d)(?:\d[ -]?){8,}\d(?!\d)")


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
    last4: str
    period: Period
    txns: list[Txn] = field(default_factory=list)
    opening: Decimal | None = None  # printed balances, for bank reconciliation
    closing: Decimal | None = None
    mapping: dict[str, str] = field(default_factory=dict)  # column roles used, for review
    signature: str = ""  # header fingerprint, keys the remembered mapping
    headers: list[str] = field(default_factory=list)
    skipped_rows: int = 0  # non-blank lines without a date, such as totals and footers


def mask_long_numbers(text: str) -> str:
    """Keep only the last 4 digits of anything long enough to be an account, card or phone."""
    return _LONG_NUMBER.sub(lambda m: "••" + re.sub(r"\D", "", m.group())[-4:], text)


def normalise_description(text: str) -> str:
    return _WS.sub(" ", text).strip().upper()
