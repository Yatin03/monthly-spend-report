"""What a ledger line means for the money totals: spending, income, refund, fee, etc."""

from __future__ import annotations

import re
from decimal import Decimal
from enum import StrEnum

from billdiff.core.types import AccountKind, Txn, normalise_description

_REFUND = re.compile(r"\b(REFUND|REFUNDED|REVERSAL|REVERSED|CASHBACK|REV)\b")
_INCOME = re.compile(r"\b(SALARY|SAL|INTEREST PAID|INT CREDIT|DIVIDEND)\b")
_PAYMENT_RECEIVED = re.compile(r"\b(PAYMENT|PMT|THANK YOU|AUTOPAY)\b")
_PAYS_A_CARD = re.compile(
    r"\b(CARD PMT|CARD PAYMENT|CC PAYMENT|CC PMT|CCPMT|CREDIT CARD|CC BILLPAY|CRED CLUB)\b"
)
_MOVES_MONEY = re.compile(r"\b(NEFT|IMPS|RTGS|UPI|TRANSFER|TRF|TPT|SELF|BILLPAY|AUTOPAY)\b")
_FEE = re.compile(
    r"\b(INTEREST CHARGED|LATE FEE|LATE PAYMENT FEE|ANNUAL FEE|FOREX|FINANCE CHARGES?"
    r"|GST|IGST|CGST|SGST)\b"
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
    FOREIGN = "foreign"  # no INR amount printed: kept out of every INR total


SPEND_KINDS = frozenset({Kind.SPENDING, Kind.FEE, Kind.REFUND, Kind.EMI_PRINCIPAL})


def is_refund(description: str) -> bool:
    return _REFUND.search(normalise_description(description)) is not None


def can_leave_as_transfer(description: str) -> bool:
    """A bank debit that says it pays a card or moves money, not a shop purchase."""
    text = normalise_description(description)
    return bool(_PAYS_A_CARD.search(text) or _MOVES_MONEY.search(text))


def can_arrive_as_transfer(description: str, kind: AccountKind) -> bool:
    text = normalise_description(description)
    if _REFUND.search(text) or _INCOME.search(text):
        return False
    pattern = _PAYMENT_RECEIVED if kind == AccountKind.CARD else _MOVES_MONEY
    return pattern.search(text) is not None


def classify(txn: Txn, kind: AccountKind) -> Kind:
    text = normalise_description(txn.description)
    if txn.transfer_group is not None:
        return Kind.TRANSFER
    if txn.currency != "INR":
        return Kind.FOREIGN
    if kind == AccountKind.CARD and _EMI_CONVERSION.search(text):
        return Kind.EMI_PRINCIPAL
    if txn.amount < 0:
        if kind == AccountKind.BANK and _PAYS_A_CARD.search(text):
            return Kind.CARD_PAYMENT_UNMATCHED
        return Kind.FEE if _FEE.search(text) else Kind.SPENDING
    if _REFUND.search(text):
        return Kind.REFUND
    if kind == AccountKind.BANK and _INCOME.search(text):
        return Kind.INCOME
    if kind == AccountKind.CARD and _PAYMENT_RECEIVED.search(text):
        return Kind.CARD_PAYMENT_UNMATCHED
    return Kind.OTHER_CREDIT


def spending_amount(kind: Kind, amount: Decimal) -> Decimal:
    """Positive spend contribution. Refunds reduce it.

    Banks print an EMI conversion either as a debit in place of the purchase (ignored) or as
    a credit cancelling a purchase already listed (reduces spending). Either way only the
    instalments are left.
    """
    if kind in (Kind.SPENDING, Kind.FEE, Kind.REFUND):
        return -amount
    if kind == Kind.EMI_PRINCIPAL and amount > 0:
        return -amount
    return Decimal("0.00")
