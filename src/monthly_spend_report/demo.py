"""Fictional data: 12 complete months, 2 banks and 2 cards, imported through the real pipeline.

Nothing here is personal. Names, numbers and amounts are invented. Card payments equal
the previous month's card charges, so transfers match exactly, as they do in real life.
"""

from __future__ import annotations

import calendar
import csv
import io
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from random import Random

from monthly_spend_report.core.types import AccountKind, Period
from monthly_spend_report.service import CardTotals, review_import, save_review
from monthly_spend_report.store.repo import Repo

ZERO = Decimal("0.00")
YEAR = 2026
MONTHS = range(1, 13)

BANK_A = ("Demo Bank A", AccountKind.BANK, "1234")
BANK_B = ("Demo Bank B", AccountKind.BANK, "5555")
CARD_A = ("Demo Card A", AccountKind.CARD, "9876")
CARD_B = ("Demo Card B", AccountKind.CARD, "5544")


@dataclass(slots=True)
class Line:
    day: int
    text: str
    amount: Decimal  # signed: negative = money out (debit / spend)


def _d(month: int, day: int) -> date:
    return date(YEAR, month, day)


def _spend(rnd: Random, low: int, high: int) -> Decimal:
    return Decimal(-rnd.randint(low * 100, high * 100)) / 100


def _card_a_charges(month: int, rnd: Random) -> list[Line]:
    """This month's card A charges and refunds. Payments are added separately."""
    lines = [
        Line(2, "BIGBASKET ORDER 884213", _spend(rnd, 2800, 4200)),
        Line(4, "AMAZON MARKETPLACE ORDER 4431", _spend(rnd, 600, 2400)),
        Line(6, "SWIGGY ORDER 991", _spend(rnd, 350, 900)),
        Line(9, "HPCL PETROL PUMP 2213", _spend(rnd, 1500, 2600)),
        Line(12, "BLUE TOKAI COFFEE", Decimal("-450.00")),
        Line(16, "ZOMATO ORDER 7710", _spend(rnd, 400, 1100)),
        Line(20, "BIGBASKET ORDER 990101", _spend(rnd, 1200, 2600)),
        Line(22, "UBER TRIP 55120", _spend(rnd, 180, 520)),
        Line(25, "PHARMEASY ORDER 3381", _spend(rnd, 250, 900)),
        Line(28, "NETFLIX SUBSCRIPTION", Decimal("-649.00") if month < 7 else Decimal("-699.00")),
    ]
    if month == 3:
        lines.append(Line(2, "EMI CONVERSION AMAZON 12000", Decimal("-12000.00")))
    if 4 <= month <= 9:
        lines.append(Line(3, f"EMI {month - 3}/6 AMAZON", Decimal("-2040.00")))
    if month % 2 == 0:
        lines.append(Line(9, "FUEL SURCHARGE 1%", Decimal("-20.00")))
    if month == 8:
        lines.append(Line(26, "FUEL SURCHARGE WAIVER", Decimal("20.00")))
    if month == 5:
        lines.append(Line(18, "ELECTRONICS MART REFUND", Decimal("500.00")))
    if month == 6:  # looks like a double charge, three days apart
        lines.append(Line(19, "UBER TRIP 55120", Decimal(-300)))
        lines.append(Line(22, "UBER TRIP 55120", Decimal(-300)))
    if month == 11:
        lines.append(Line(12, "BLUE TOKAI COFFEE", Decimal("-450.00")))  # two real coffees
        lines.append(Line(17, "LANTERN VENTURES 4471", Decimal("-1830.50")))  # unclear on purpose
    if month == 12:
        lines.append(Line(11, "NORTHWIND PHARMACY 118", Decimal("-764.25")))  # a new merchant
    if month == 8:  # one unusually large purchase
        lines.append(Line(13, "AMAZON MARKETPLACE ORDER 7812", Decimal("-24500.00")))
    return lines


def _card_b_charges(month: int, rnd: Random) -> list[Line]:
    lines = [
        Line(3, "MYNTRA ORDER 2201", _spend(rnd, 900, 3200)),
        Line(7, "INDIGO AIRLINES BOOKING 6613", _spend(rnd, 3500, 6500)),
        Line(11, "CAFE MOCHA KORAMANGALA", _spend(rnd, 250, 700)),
        Line(15, "IRCTC TICKET 88120", _spend(rnd, 600, 1400)),
        Line(21, "SPOTIFY PREMIUM", Decimal("-119.00")),
        Line(24, "FOREX MARKUP 3.5% ON USD 12.00", Decimal("-35.00")),
    ]
    if month in (6, 12):
        lines.append(Line(15, "CONVENIENCE FEE RAIL BOOKING", Decimal("-35.40")))
    if month == 2:
        lines.append(Line(10, "ANNUAL FEE", Decimal("-499.00")))
        lines.append(Line(10, "GST ON ANNUAL FEE", Decimal("-89.82")))
    if month == 10:
        lines.append(Line(9, "LATE PAYMENT FEE", Decimal("-500.00")))
        lines.append(Line(9, "INTEREST CHARGED", Decimal("-200.00")))
        lines.append(Line(9, "GST ON INTEREST", Decimal("-36.00")))
    return lines


def _net_due(lines: list[Line]) -> Decimal:
    """What the card asks for: charges minus refunds, as a positive amount."""
    return -sum((line.amount for line in lines), ZERO)


def _card_csv(lines: list[Line], month: int) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Transaction Date", "Description", "Amount", "Dr/Cr"])
    for line in sorted(lines, key=lambda x: x.day):
        drcr = "Cr" if line.amount > 0 else "Dr"
        w.writerow(
            [_d(month, line.day).strftime("%d-%m-%Y"), line.text, f"{abs(line.amount):,.2f}", drcr]
        )
    return buf.getvalue().encode()


def _bank_csv(lines: list[Line], month: int, opening: Decimal) -> tuple[bytes, Decimal]:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Date", "Narration", "Withdrawal Amt.", "Deposit Amt.", "Closing Balance"])
    balance = opening
    for line in sorted(lines, key=lambda x: x.day):
        balance += line.amount
        debit = f"{abs(line.amount):,.2f}" if line.amount < 0 else ""
        credit = f"{line.amount:,.2f}" if line.amount > 0 else ""
        w.writerow(
            [_d(month, line.day).strftime("%d/%m/%Y"), line.text, debit, credit, f"{balance:,.2f}"]
        )
    return buf.getvalue().encode(), balance


def _month_period(month: int) -> Period:
    return Period(_d(month, 1), _d(month, calendar.monthrange(YEAR, month)[1]))


@dataclass(frozen=True, slots=True)
class DemoStatement:
    filename: str
    data: bytes
    account: tuple[str, AccountKind, str]
    period: Period
    totals: CardTotals | None = None


def _card_totals(charges: dict[int, list[Line]], month: int, error: Decimal = ZERO) -> CardTotals:
    """Each card is paid in full, so this month's total due is this month's net charges."""
    following = date(YEAR + month // 12, month % 12 + 1, 18)
    previous = _net_due(charges[month - 1]) if month > 1 else ZERO
    return CardTotals(previous, _net_due(charges[month]) + error, following)


def build_statements() -> list[DemoStatement]:
    """Every fictional statement, oldest first."""
    rnd = Random(20260101)  # noqa: S311 - fixed seed, fictional data; not security
    charges_a = {m: _card_a_charges(m, rnd) for m in MONTHS}
    charges_b = {m: _card_b_charges(m, rnd) for m in MONTHS}
    bank_a_balance, bank_b_balance = Decimal("10000.00"), Decimal("5000.00")
    out: list[DemoStatement] = []

    for m in MONTHS:
        bank_a = [
            Line(1, "SALARY ACME LABS", Decimal("90000.00")),
            Line(3, "NEFT RENT DEMO LANDLORD", Decimal("-18000.00")),
            Line(10, "IMPS TO SAVINGS DEMO BANK B", Decimal("-2000.00")),
            Line(14, "ATM WDL 0023 MG ROAD", Decimal(-100 * rnd.randint(20, 50))),
            Line(19, f"UPI/RAHUL DEMO/{rnd.randint(10000, 99999)}", _spend(rnd, 200, 900)),
        ]
        bank_b = [Line(10, "IMPS FROM DEMO BANK A", Decimal("2000.00"))]
        if m % 3 == 0:
            bank_b.append(Line(15, "INT CREDIT QUARTERLY", Decimal("450.00")))
        card_a, card_b = list(charges_a[m]), list(charges_b[m])
        if m > 1:  # last month's due: a credit on the card and a debit at the bank
            due_a, due_b = _net_due(charges_a[m - 1]), _net_due(charges_b[m - 1])
            card_a.append(Line(5, "PAYMENT RECEIVED - THANK YOU", due_a))
            card_b.append(Line(6, "PAYMENT RECEIVED - THANK YOU", due_b))
            bank_a.append(Line(5, "NEFT-CARD PMT ••9876", -due_a))
            bank_a.append(Line(6, "NEFT-CARD PMT ••5544", -due_b))

        data_a, bank_a_balance = _bank_csv(bank_a, m, bank_a_balance)
        data_b, bank_b_balance = _bank_csv(bank_b, m, bank_b_balance)
        period, tag = _month_period(m), f"{YEAR}-{m:02d}.csv"
        # The last card B statement is out by 50.00 on purpose, to show "Not verified".
        error = Decimal("50.00") if m == 12 else ZERO
        out += [
            DemoStatement(f"bank-a-{tag}", data_a, BANK_A, period),
            DemoStatement(f"bank-b-{tag}", data_b, BANK_B, period),
            DemoStatement(
                f"card-a-{tag}", _card_csv(card_a, m), CARD_A, period, _card_totals(charges_a, m)
            ),
            DemoStatement(
                f"card-b-{tag}",
                _card_csv(card_b, m),
                CARD_B,
                period,
                _card_totals(charges_b, m, error),
            ),
        ]
    return out


def load_demo(repo: Repo) -> int:
    """Import every fictional statement through the normal review and save path."""
    saved = 0
    for s in build_statements():
        label, kind, last4 = s.account
        review = review_import(
            repo,
            filename=s.filename,
            data=s.data,
            account_label=label,
            account_kind=kind,
            last4=last4,
            period=s.period,
            totals=s.totals,
        )
        saved += save_review(repo, review) is not None
    return saved
