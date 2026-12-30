"""Which months are complete enough to compare, and which accounts are missing."""

from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import date

from billdiff.core.types import Period


@dataclass(frozen=True, slots=True)
class MonthCoverage:
    year: int
    month: int
    complete: bool
    missing_accounts: tuple[str, ...]


def month_period(year: int, month: int) -> Period:
    last = calendar.monthrange(year, month)[1]
    return Period(date(year, month, 1), date(year, month, last))


def coverage_for_month(year: int, month: int, statements: dict[str, list[Period]]) -> MonthCoverage:
    """A month is complete only when every known account has a statement covering all of it."""
    target = month_period(year, month)
    missing = []
    for label, periods in sorted(statements.items()):
        covered = any(p.start <= target.start and p.end >= target.end for p in periods)
        if not covered:
            missing.append(label)
    return MonthCoverage(year, month, complete=not missing, missing_accounts=tuple(missing))
