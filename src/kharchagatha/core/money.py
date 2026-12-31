"""Money parsing and formatting. Decimal only, never floats."""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation

_CENT = Decimal("0.01")
_STRIP = re.compile(r"(?i)(₹|\brs\.?|\binr\b|,|\s)")
_SUFFIX = re.compile(r"(?i)\(?(dr|cr)\)?\.?$")


class MoneyError(ValueError):
    """Raised when text cannot be read as an exact money amount."""


def parse_amount(text: str) -> Decimal:
    """Parse a printed amount into a signed Decimal.

    Accepts ₹1,23,456.78, 1,234.5, (250.00), -250.00, 250.00 Dr (debit, negative)
    and 250.00 Cr (credit, positive). Refuses more than two decimal places rather
    than rounding silently.
    """
    raw = text.strip().replace("\u2212", "-")
    if raw == "":
        raise MoneyError("empty amount")

    negative = False
    suffix = _SUFFIX.search(raw)
    if suffix:
        negative = suffix.group(1).lower() == "dr"
        raw = raw[: suffix.start()].strip()

    if raw.startswith("(") and raw.endswith(")"):
        negative = True
        raw = raw[1:-1]

    cleaned = _STRIP.sub("", raw)
    if cleaned.startswith("-"):
        negative = True
        cleaned = cleaned[1:]
    if cleaned.startswith("+"):
        cleaned = cleaned[1:]

    try:
        value = Decimal(cleaned)
    except InvalidOperation as exc:
        raise MoneyError(f"not an amount: {text!r}") from exc
    if not value.is_finite():
        raise MoneyError(f"not an amount: {text!r}")
    if value != value.quantize(_CENT):
        raise MoneyError(f"more than two decimal places: {text!r}")

    value = value.quantize(_CENT)
    return -value if negative else value


def format_inr(amount: Decimal, *, symbol: bool = True) -> str:
    """Format with Indian digit grouping: 123456.78 -> ₹1,23,456.78."""
    quantized = amount.quantize(_CENT)
    sign = "-" if quantized < 0 else ""
    whole, frac = f"{abs(quantized):.2f}".split(".")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        groups: list[str] = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        whole = ",".join([*groups, tail])
    prefix = "₹" if symbol else ""
    return f"{sign}{prefix}{whole}.{frac}"
