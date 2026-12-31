"""Overlapping statements: add only what the ledger does not already hold.

Inside the window where both statements cover the same dates, each key
(date, amount, normalised description) is kept at max(count in stored, count in
incoming). Two identical genuine purchases survive, and a re-imported copy adds
nothing. Outside the window, incoming rows are new and are added as they are.
"""

from __future__ import annotations

from collections import Counter
from datetime import date
from decimal import Decimal

from monthly_spend_report.core.types import Period, Txn


def rows_to_add(
    stored: list[Txn],
    incoming: list[Txn],
    stored_period: Period | None,
    incoming_period: Period,
) -> list[Txn]:
    """Return the incoming rows that must be inserted to avoid duplicates."""
    window = stored_period.intersect(incoming_period) if stored_period else None
    if window is None:
        return list(incoming)

    def in_window(t: Txn) -> bool:
        return window.start <= t.txn_date <= window.end

    stored_counts = Counter(t.dedupe_key for t in stored if in_window(t))
    seen: Counter[tuple[date, Decimal, str]] = Counter()
    result: list[Txn] = []
    for t in incoming:
        if not in_window(t):
            result.append(t)
            continue
        key = t.dedupe_key
        seen[key] += 1
        if seen[key] > stored_counts[key]:
            result.append(t)
    return result
