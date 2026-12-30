"""Editable category rules. First matching rule wins; unclear items stay Uncategorised."""

from __future__ import annotations

import re
from dataclasses import dataclass

from billdiff.core.types import normalise_description

UNCATEGORISED = "Uncategorised"
PEOPLE = "Payments to people"


@dataclass(frozen=True, slots=True)
class Rule:
    pattern: str  # uppercase substring of the normalised description
    category: str


# Order matters: more specific patterns come first (e.g. Amazon Prime before Amazon).
DEFAULT_RULES: tuple[Rule, ...] = (
    Rule("AMAZON PRIME", "Subscriptions"),
    Rule("NETFLIX", "Subscriptions"),
    Rule("SPOTIFY", "Subscriptions"),
    Rule("YOUTUBE", "Subscriptions"),
    Rule("HOTSTAR", "Subscriptions"),
    Rule("APPLE.COM/BILL", "Subscriptions"),
    Rule("BIGBASKET", "Groceries"),
    Rule("BLINKIT", "Groceries"),
    Rule("ZEPTO", "Groceries"),
    Rule("DMART", "Groceries"),
    Rule("SWIGGY", "Dining"),
    Rule("ZOMATO", "Dining"),
    Rule("RESTAURANT", "Dining"),
    Rule("CAFE", "Dining"),
    Rule("COFFEE", "Dining"),
    Rule("AMAZON", "Shopping"),
    Rule("FLIPKART", "Shopping"),
    Rule("MYNTRA", "Shopping"),
    Rule("UBER", "Travel"),
    Rule("OLA CABS", "Travel"),
    Rule("RAPIDO", "Travel"),
    Rule("IRCTC", "Travel"),
    Rule("MAKEMYTRIP", "Travel"),
    Rule("INDIGO", "Travel"),
    Rule("PETROL", "Fuel"),
    Rule("INDIAN OIL", "Fuel"),
    Rule("HPCL", "Fuel"),
    Rule("BPCL", "Fuel"),
    Rule("IOCL", "Fuel"),
    Rule("PHARMEASY", "Health"),
    Rule("APOLLO", "Health"),
    Rule("PHARMACY", "Health"),
    Rule("ATM WDL", "Cash"),
    Rule("ATM CASH", "Cash"),
    Rule("LATE FEE", "Fees"),
    Rule("ANNUAL FEE", "Fees"),
    Rule("FOREX", "Fees"),
    Rule("INTEREST CHARGED", "Fees"),
    Rule("FINANCE CHARGE", "Fees"),
    Rule("GST", "Fees"),
    Rule("RENT", "Rent"),
)


def _whole_word(pattern: str, text: str) -> bool:
    """Match whole words only, so RENT does not match CURRENT."""
    return re.search(rf"(?<![A-Z0-9]){re.escape(pattern)}(?![A-Z0-9])", text) is not None


def categorise(description: str, rules: tuple[Rule, ...] = DEFAULT_RULES) -> str:
    text = normalise_description(description)
    for rule in rules:
        if _whole_word(rule.pattern, text):
            return rule.category
    if "UPI" in text:
        return PEOPLE
    return UNCATEGORISED


def merchant_of(description: str) -> str:
    """Rough merchant name: first two words without reference numbers."""
    words = [
        w for w in normalise_description(description).split() if not any(c.isdigit() for c in w)
    ]
    return " ".join(words[:2]) or UNCATEGORISED
