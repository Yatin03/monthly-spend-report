"""What changed between two complete months. Every step is an exact Decimal difference."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from decimal import Decimal

ZERO = Decimal("0.00")


@dataclass(frozen=True, slots=True)
class SpendRow:
    category: str
    merchant: str
    amount: Decimal  # positive spend contribution, from classify.spending_amount


@dataclass(slots=True)
class Step:
    category: str
    delta: Decimal
    merchants: dict[str, Decimal] = field(default_factory=dict)


@dataclass(slots=True)
class Waterfall:
    prev_total: Decimal
    cur_total: Decimal
    steps: list[Step]

    @property
    def difference(self) -> Decimal:
        return self.cur_total - self.prev_total


def what_changed(prev: Iterable[SpendRow], cur: Iterable[SpendRow]) -> Waterfall:
    prev_rows, cur_rows = list(prev), list(cur)
    by_cat: dict[str, Decimal] = defaultdict(lambda: ZERO)
    by_merchant: dict[tuple[str, str], Decimal] = defaultdict(lambda: ZERO)

    for row in cur_rows:
        by_cat[row.category] += row.amount
        by_merchant[(row.category, row.merchant)] += row.amount
    for row in prev_rows:
        by_cat[row.category] -= row.amount
        by_merchant[(row.category, row.merchant)] -= row.amount

    steps: list[Step] = []
    for category in sorted(by_cat, key=lambda c: (-abs(by_cat[c]), c)):
        delta = by_cat[category]
        if delta == ZERO:
            continue
        merchants = {m: d for (c, m), d in by_merchant.items() if c == category and d != ZERO}
        steps.append(Step(category, delta, dict(sorted(merchants.items()))))

    waterfall = Waterfall(
        prev_total=sum((r.amount for r in prev_rows), ZERO),
        cur_total=sum((r.amount for r in cur_rows), ZERO),
        steps=steps,
    )
    # The reasons must add up exactly to the difference. Fail loudly if they do not.
    assert sum((s.delta for s in steps), ZERO) == waterfall.difference
    return waterfall
