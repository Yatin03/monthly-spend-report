"""What a ledger line means for the money totals: spending, income, refund, fee, etc."""

from __future__ import annotations

import re
from decimal import Decimal
from enum import StrEnum

from billdiff.core.types import AccountKind, Txn, normalise_description

_REFUND = re.compile(r"\b(REFUND|REFUNDED|REVERSAL|REVERSED|CASHBACK|REV)\b")
_INCOME = re.compile(r"\b(SALARY|SAL|INTEREST PAID|INT CREDIT|DIVIDEND)\b")
_CARD_PAYMENT = re.compile(r"\b(PAYMENT|PMT|THANK YOU)\b")
_FEE = re.compile(
    r"\b(INTEREST CHARGED|LATE FEE|ANNUAL FEE|FOREX|FINANCE CHARGE|GST|IGST|CGST|SGST)\b"
)
_EMI_CONVERSION = re.compile(r"\b(EMI CONV|CONVERTED TO EMI|EMI CONVERSION)\b")


class Kind(StrEnum):
    SPENDING = "spending"
    FEE = "fee"
    REFUND = "refund"
    INCOME = "income"
    TRANSFER = "transfer"
    CARD_PAYMENT_UNMATCHED = "card_payment_unmatched"
    EMI_PRINCIPAL = "emi_principal"
    OTHER_CREDIT = "other_credit"


def classify(txn: Txn, kind: AccountKind) -> Kind:
    text = normalise_description(txn.description)
    if txn.transfer_group is not None:
        return Kind.TRANSFER
    if txn.amount < 0:
        if kind == AccountKind.CARD and _EMI_CONVERSION.search(text):
            return Kind.EMI_PRINCIPAL
        if _FEE.search(text):
            return Kind.FEE
        return Kind.SPENDING
    if _REFUND.search(text):
        return Kind.REFUND
    if kind == AccountKind.BANK and _INCOME.search(text):
        return Kind.INCOME
    if kind == AccountKind.CARD and _CARD_PAYMENT.search(text):
        return Kind.CARD_PAYMENT_UNMATCHED
    return Kind.OTHER_CREDIT


def spending_amount(kind: Kind, amount: Decimal) -> Decimal:
    """Positive spend contribution. Refunds reduce spending; fees are spending."""
    if kind in (Kind.SPENDING, Kind.FEE):
        return -amount
    if kind == Kind.REFUND:
        return -amount
    return Decimal("0.00")
