"""Statement arithmetic. A statement is verified only when the printed total matches exactly."""

from __future__ import annotations

from collections.abc import Iterable
from decimal import Decimal

from monthly_spend_report.core.types import Reconciliation

_ZERO = Decimal("0.00")


def reconcile_bank(
    opening: Decimal | None,
    closing: Decimal | None,
    amounts: Iterable[Decimal],
) -> Reconciliation:
    """opening + credits - debits = closing. amounts are signed (debits negative)."""
    if opening is None or closing is None:
        return Reconciliation(_ZERO, None, "no opening or closing balance in the file")
    expected = opening + sum(amounts, _ZERO)
    return Reconciliation(expected, closing)


def reconcile_card(
    *,
    previous_due: Decimal | None,
    purchases: Decimal,
    charges: Decimal,
    payments: Decimal,
    credits: Decimal,
    total_due: Decimal | None,
) -> Reconciliation:
    """previous due + purchases + charges - payments - credits = total due.

    All inputs are positive magnitudes as printed on the statement.
    """
    if previous_due is None or total_due is None:
        return Reconciliation(_ZERO, None, "no previous or total due in the file")
    expected = previous_due + purchases + charges - payments - credits
    return Reconciliation(expected, total_due)
