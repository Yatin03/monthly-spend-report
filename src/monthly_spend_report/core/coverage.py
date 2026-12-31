"""Which months are complete enough to compare, and which accounts are missing."""

from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import date, timedelta

from monthly_spend_report.core.types import Period


@dataclass(frozen=True, slots=True)
class MonthCoverage:
    year: int
    month: int
    complete: bool
    missing_accounts: tuple[str, ...]


def month_period(year: int, month: int) -> Period:
    last = calendar.monthrange(year, month)[1]
    return Period(date(year, month, 1), date(year, month, last))


def without(period: Period, gone: Period) -> list[Period]:
    """The parts of a period before and after the days that are gone."""
    day = timedelta(days=1)
    out = []
    if period.start < gone.start:
        out.append(Period(period.start, min(period.end, gone.start - day)))
    if period.end > gone.end:
        out.append(Period(max(period.start, gone.end + day), period.end))
    return out


def covers(periods: list[Period], target: Period) -> bool:
    """True when the periods together leave no gap in target (card cycles rarely match months)."""
    next_day = target.start
    for p in sorted(periods, key=lambda p: p.start):
        if p.start > next_day:
            return False
        if p.end >= target.end:
            return True
        next_day = max(next_day, p.end + timedelta(days=1))
    return False


def coverage_for_month(year: int, month: int, statements: dict[str, list[Period]]) -> MonthCoverage:
    """A month is complete only when every known account is covered on every day of it."""
    target = month_period(year, month)
    if not statements:  # no statements at all is not a complete month
        return MonthCoverage(year, month, complete=False, missing_accounts=())
    missing = []
    for label, periods in sorted(statements.items()):
        if not covers(periods, target):
            missing.append(label)
    return MonthCoverage(year, month, complete=not missing, missing_accounts=tuple(missing))
