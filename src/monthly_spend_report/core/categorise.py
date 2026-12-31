"""Editable category rules. First matching rule wins; unclear items stay Uncategorised."""

from __future__ import annotations

import re
from dataclasses import dataclass

from monthly_spend_report.core.fees import fee_type
from monthly_spend_report.core.types import normalise_description

UNCATEGORISED = "Uncategorised"
PEOPLE = "Payments to people"
RAILS = {"UPI", "NEFT", "IMPS", "RTGS", "POS", "DR", "CR", "P2A", "P2M", "ECOM"}
BUSINESS_WORDS = set(
    "STORE STORES MART SHOP TRADERS TRADING ENTERPRISES SERVICES SOLUTIONS LTD LIMITED PVT LLP "
    "INDIA FOODS KITCHEN HOTEL MEDICAL MEDICALS ELECTRONICS FASHION SUPERMARKET BAKERY SALON "
    "GYM SCHOOL CLINIC HOSPITAL TECH ONLINE PAY BILL".split()
)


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
    Rule("JIOHOTSTAR", "Subscriptions"),
    Rule("SONYLIV", "Subscriptions"),
    Rule("ZEE5", "Subscriptions"),
    Rule("AUDIBLE", "Subscriptions"),
    Rule("GOOGLE ONE", "Subscriptions"),
    Rule("ICLOUD", "Subscriptions"),
    Rule("APPLE MUSIC", "Subscriptions"),
    Rule("MICROSOFT 365", "Subscriptions"),
    Rule("ADOBE", "Subscriptions"),
    Rule("DROPBOX", "Subscriptions"),
    Rule("OPENAI", "Subscriptions"),
    Rule("CHATGPT", "Subscriptions"),
    Rule("CLAUDE.AI", "Subscriptions"),
    Rule("LINKEDIN PREMIUM", "Subscriptions"),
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
    text, merchant = normalise_description(description), merchant_of(description)
    for rule in rules:
        if _whole_word(rule.pattern, text) or rule.pattern == merchant:
            return rule.category
    if fee_type(text):
        return "Fees"
    if looks_like_person(text):
        return PEOPLE
    return UNCATEGORISED


def looks_like_person(text: str) -> bool:
    """A UPI payment to one to three plain words with no business word in them.

    Anything else stays Uncategorised: an unclear payee is never guessed.
    """
    if not _whole_word("UPI", text):
        return False
    words = _name_words(text)
    return 1 <= len(words) <= 3 and not BUSINESS_WORDS & set(words)


def _name_words(description: str) -> list[str]:
    parts = re.split(r"[\s/*|:_-]+", normalise_description(description))
    return [
        w
        for w in parts
        if w and w not in RAILS and "@" not in w and not re.search(r"[\d\u2022]", w)
    ]


def merchant_of(description: str) -> str:
    """Rough merchant name: first two words, without payment rails or reference numbers."""
    return " ".join(_name_words(description)[:2]) or "UNKNOWN"
