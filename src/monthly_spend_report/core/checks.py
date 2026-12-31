"""Things worth a second look. These only flag; nothing is ever changed or removed."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from statistics import median

from monthly_spend_report.core.categorise import NO_PAYEE

DUPLICATE_DAYS = 3
UNUSUAL_TIMES = 3
MIN_HISTORY = 4
STABLE = Decimal("1.15")


@dataclass(frozen=True, slots=True)
class Charge:
    id: int
    day: date
    merchant: str
    amount: Decimal  # positive = money out

    @property
    def month(self) -> str:
        return self.day.strftime("%Y-%m")


@dataclass(frozen=True, slots=True)
class Standing:
    merchant: str
    months: int
    first: Decimal
    latest: Decimal
    previous: Decimal
    last_seen: date
    ids: tuple[int, ...]


def by_merchant(charges: Sequence[Charge]) -> dict[str, list[Charge]]:
    groups: dict[str, list[Charge]] = defaultdict(list)
    for c in sorted(charges, key=lambda c: (c.day, c.id)):
        if c.merchant != NO_PAYEE:  # these are not one merchant
            groups[c.merchant].append(c)
    return groups


def possible_duplicates(charges: Sequence[Charge]) -> set[int]:
    """Same merchant and amount within three days, including the same day."""
    found: set[int] = set()
    for group in by_merchant(charges).values():
        same: dict[Decimal, list[Charge]] = defaultdict(list)
        for c in group:
            same[c.amount].append(c)
        for run in same.values():
            for a, b in zip(run, run[1:], strict=False):
                if (b.day - a.day).days <= DUPLICATE_DAYS:
                    found |= {a.id, b.id}
    return found


def unusual_amounts(charges: Sequence[Charge]) -> set[int]:
    """More than three times what this merchant normally costs."""
    found: set[int] = set()
    for group in by_merchant(charges).values():
        if len(group) < MIN_HISTORY:
            continue
        for c in group:
            usual = median(o.amount for o in group if o.id != c.id)
            if c.amount > UNUSUAL_TIMES * usual:
                found.add(c.id)
    return found


def new_merchants(charges: Sequence[Charge]) -> set[int]:
    """First-ever charges from the latest month, once there is earlier history to compare."""
    if not charges:
        return set()
    latest = max(c.month for c in charges)
    if all(c.month == latest for c in charges):
        return set()
    return {g[0].id for g in by_merchant(charges).values() if g[0].month == latest}


def standing_charges(charges: Sequence[Charge]) -> list[Standing]:
    """Once-a-month charges seen in 3+ months, each within 15% of the one before.

    The biggest comes first.
    """
    out = []
    for merchant, group in by_merchant(charges).items():
        months = {c.month for c in group}
        if len(months) < 3 or len(group) != len(months):
            continue
        amounts = [c.amount for c in group]
        steady = all(
            max(a, b) <= min(a, b) * STABLE for a, b in zip(amounts, amounts[1:], strict=False)
        )
        if steady:
            out.append(
                Standing(
                    merchant,
                    len(months),
                    amounts[0],
                    amounts[-1],
                    amounts[-2],
                    group[-1].day,
                    tuple(c.id for c in group),
                )
            )
    return sorted(out, key=lambda s: (-s.latest, s.merchant))
