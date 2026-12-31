"""Recognise the charges banks and cards add on top of what you buy."""

from __future__ import annotations

import re
from dataclasses import dataclass

from monthly_spend_report.core.types import normalise_description

_CHARGE = r"(?:FEES?|CHARGES?|CHGS?|CHRGS?|PENALTY)"


@dataclass(frozen=True, slots=True)
class FeeType:
    name: str
    hidden: bool  # small print most people never notice, unlike interest or an annual fee
    pattern: re.Pattern[str]


def _type(name: str, pattern: str, *, hidden: bool) -> FeeType:
    return FeeType(name, hidden, re.compile(rf"\b(?:{pattern})\b"))


# The first match wins, so tax on a late fee is tax, and a late fee is not "other".
FEE_TYPES = (
    _type("GST on charges", r"GST|IGST|CGST|SGST|UTGST", hidden=True),
    _type("Late fees", rf"LATE (?:PAYMENT |PMT )?{_CHARGE}", hidden=False),
    _type("Over-limit fees", rf"OVER ?LIMIT(?: {_CHARGE})?", hidden=False),
    _type(
        "Annual and joining fees",
        rf"(?:ANNUAL|JOINING|RENEWAL|CARD MEMBERSHIP) {_CHARGE}|CARD AMC",
        hidden=False,
    ),
    _type("Foreign currency charges", rf"FOREX|(?:CROSS )?CURRENCY {_CHARGE}|DCC", hidden=True),
    _type("Surcharges", r"SURCHARGE", hidden=True),
    _type(
        "Convenience and processing fees",
        rf"(?:CONVENIENCE|CONV|PROCESSING|PROC|PLATFORM|SERVICE|HANDLING|REDEMPTION) {_CHARGE}",
        hidden=True,
    ),
    _type(
        "Cash withdrawal fees",
        rf"CASH (?:ADVANCE|WITHDRAWAL|WDL) {_CHARGE}|ATM (?:\S+ ){{0,2}}{_CHARGE}",
        hidden=True,
    ),
    _type(
        "Bank account charges",
        rf"(?:SMS|ALERTS?|MIN BAL|MINIMUM BALANCE|NON MAINTENANCE|AMB|DEBIT CARD|CHEQUE BOOK"
        rf"|CHQ BOOK|RETURN|RTN|BOUNCE|NACH|ECS|FOLIO|STATEMENT|DUPLICATE CARD"
        rf"|CARD REPLACEMENT) (?:\S+ ){{0,2}}{_CHARGE}",
        hidden=True,
    ),
    _type(
        "Interest",
        rf"INTEREST CHARGED|INTEREST {_CHARGE}|FINANCE CHARGES?|INT CHARGED",
        hidden=False,
    ),
)


def fee_type(description: str) -> FeeType | None:
    # Banks write LATE-PAYMENT-FEE and SMS_CHARGES as often as they use spaces.
    text = re.sub(r"[^A-Z0-9]+", " ", normalise_description(description))
    return next((f for f in FEE_TYPES if f.pattern.search(text)), None)
