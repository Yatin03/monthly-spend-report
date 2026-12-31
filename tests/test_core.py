from datetime import date
from decimal import Decimal
from random import Random

import pytest
from hypothesis import given
from hypothesis import strategies as st

from monthly_spend_report.core.categorise import (
    NO_PAYEE,
    PEOPLE,
    UNCATEGORISED,
    Rule,
    categorise,
    merchant_of,
)
from monthly_spend_report.core.checks import Charge, by_merchant, possible_duplicates
from monthly_spend_report.core.classify import Kind, classify, spending_amount
from monthly_spend_report.core.compare import SpendRow, what_changed
from monthly_spend_report.core.coverage import coverage_for_month
from monthly_spend_report.core.dedupe import rows_to_add
from monthly_spend_report.core.fees import fee_type
from monthly_spend_report.core.match import find_transfer_pairs
from monthly_spend_report.core.reconcile import reconcile_bank, reconcile_card
from monthly_spend_report.core.types import AccountKind, Period, Txn

D = Decimal
BANK, CARD = AccountKind.BANK, AccountKind.CARD
KINDS = {"bank-1234": BANK, "card-9876": CARD, "bank-5555": BANK}


def t(day: int, desc: str, amt: str, acct: str = "card-9876", month: int = 11) -> Txn:
    return Txn(date(2026, month, day), desc, D(amt), account=acct)


# --- card payment and own transfers -------------------------------------------------


def test_card_payment_matches_bank_debit_exactly_once() -> None:
    bank_debit = t(5, "NEFT-CARD PMT", "-21450.00", acct="bank-1234")
    card_credit = t(5, "PAYMENT RECEIVED - THANK YOU", "21450.00", acct="card-9876")
    pairs = find_transfer_pairs([bank_debit, card_credit], KINDS)
    assert pairs == [(bank_debit, card_credit)]


def test_card_purchase_never_pairs_with_salary_of_same_amount() -> None:
    purchase = t(4, "AMAZON", "-50000.00", acct="card-9876")
    salary = t(5, "SALARY NOV", "50000.00", acct="bank-1234")
    assert find_transfer_pairs([purchase, salary], KINDS) == []


def test_own_transfer_between_two_banks() -> None:
    out = t(10, "IMPS TO SAVINGS", "-2000.00", acct="bank-1234")
    inn = t(11, "IMPS FROM CURRENT", "2000.00", acct="bank-5555")
    assert find_transfer_pairs([out, inn], KINDS) == [(out, inn)]


def test_ambiguous_transfer_is_not_linked() -> None:
    out = t(10, "PAYMENT", "-500.00", acct="bank-1234")
    in1 = t(10, "PAYMENT RECEIVED", "500.00", acct="card-9876")
    in2 = t(11, "PAYMENT RECEIVED", "500.00", acct="card-9876")
    assert find_transfer_pairs([out, in1, in2], KINDS) == []


def test_transfer_outside_three_days_is_not_linked() -> None:
    out = t(1, "NEFT", "-900.00", acct="bank-1234")
    inn = t(9, "PAYMENT", "900.00", acct="card-9876")
    assert find_transfer_pairs([out, inn], KINDS) == []


# --- overlapping statements and identical purchases -------------------------------


def test_overlap_keeps_identical_purchases_and_drops_copies() -> None:
    p1 = Period(date(2026, 11, 1), date(2026, 11, 15))
    p2 = Period(date(2026, 11, 10), date(2026, 11, 30))
    stored = [
        t(12, "BLUE TOKAI COFFEE", "-450.00"),
        t(12, "BLUE TOKAI COFFEE", "-450.00"),  # two genuine coffees
        t(11, "FLIPKART", "-1200.00"),
    ]
    incoming = [
        t(12, "BLUE TOKAI COFFEE", "-450.00"),
        t(12, "BLUE TOKAI COFFEE", "-450.00"),
        t(11, "FLIPKART", "-1200.00"),
        t(20, "NETFLIX", "-649.00"),
    ]
    add = rows_to_add(stored, incoming, p1, p2)
    assert [x.description for x in add] == ["NETFLIX"]


def test_overlap_adds_third_identical_purchase_seen_only_in_new_statement() -> None:
    p1 = Period(date(2026, 11, 1), date(2026, 11, 15))
    p2 = Period(date(2026, 11, 10), date(2026, 11, 30))
    stored = [t(12, "BLUE TOKAI COFFEE", "-450.00")]
    incoming = [t(12, "BLUE TOKAI COFFEE", "-450.00"), t(12, "BLUE TOKAI COFFEE", "-450.00")]
    assert len(rows_to_add(stored, incoming, p1, p2)) == 1


def test_reimporting_the_same_statement_adds_nothing() -> None:
    p = Period(date(2026, 11, 1), date(2026, 11, 30))
    rows = [t(3, "X", "-1.00"), t(3, "X", "-1.00"), t(4, "Y", "-2.00")]
    assert rows_to_add(rows, rows, p, p) == []


# --- refunds, fees, EMIs ----------------------------------------------------------


def test_refund_is_not_income_and_reduces_spending() -> None:
    refund = t(14, "ELECTRONICS MART REFUND", "500.00")
    kind = classify(refund, CARD)
    assert kind == Kind.REFUND
    assert spending_amount(kind, refund.amount) == D("-500.00")


def test_salary_is_income_and_other_credit_is_not() -> None:
    assert classify(t(1, "SALARY NOV", "90000.00", acct="bank-1234"), BANK) == Kind.INCOME
    assert classify(t(1, "UPI FROM RAHUL", "300.00", acct="bank-1234"), BANK) == Kind.OTHER_CREDIT


def test_emi_conversion_line_is_excluded_instalments_count() -> None:
    conversion = t(2, "EMI CONVERSION AMAZON", "-12000.00")
    instalment = t(3, "EMI 1/6 AMAZON", "-2040.00")
    assert classify(conversion, CARD) == Kind.EMI_PRINCIPAL
    assert classify(instalment, CARD) == Kind.SPENDING


def test_card_fees_are_fee_kind() -> None:
    assert classify(t(9, "INTEREST CHARGED", "-200.00"), CARD) == Kind.FEE
    assert classify(t(9, "GST ON INTEREST", "-36.00"), CARD) == Kind.FEE


def test_unmatched_card_payment_is_excluded_and_flagged() -> None:
    assert classify(t(5, "PAYMENT RECEIVED", "21450.00"), CARD) == Kind.CARD_PAYMENT_UNMATCHED


# --- categories -------------------------------------------------------------------


def test_default_categories_for_indian_merchants() -> None:
    assert categorise("UPI/SWIGGY/123") == "Dining"
    assert categorise("POS AMAZON PRIME MEMBERSHIP") == "Subscriptions"
    assert categorise("POS AMAZON MARKETPLACE") == "Shopping"
    assert categorise("ATM WDL 0023 MG ROAD") == "Cash"
    assert categorise("UPI/RAHUL/99887") == PEOPLE
    assert categorise("XYZ TRADING 77") == UNCATEGORISED


@pytest.mark.parametrize(
    ("text", "category"),
    [
        ("SWIGGYLIMITED BANGALORE IN", "Dining"),
        ("PYU*SWIGGY INSTAMART", "Groceries"),
        ("WWWMYNTRACOM GURGAON", "Shopping"),
        ("UPI/BLINKIT/blinkit.payu@hdfcbank/Payment from Ph/HDFC BANK/1234", "Groceries"),
        ("UPI/9988/zerodha.brk@validicici/collect", "Investments"),
        ("BIL/INFT/AIRTELPOSTPAID/998", "Bills"),
        ("ACH/HDFC ERGO/123", "Insurance"),
        ("CASH WITHDRAWAL FEE", "Fees"),
        ("HPCL FUEL SURCHARGE WAIVER", "Fees"),
        ("SALONI TRADERS LTD", UNCATEGORISED),
        ("PRESENTED CHQ 12", UNCATEGORISED),
        ("GRAND HOSPITALITY PVT", UNCATEGORISED),
    ],
)
def test_names_as_banks_really_write_them(text: str, category: str) -> None:
    assert categorise(text) == category


def test_the_users_own_rule_beats_a_known_merchant() -> None:
    assert categorise("UPI/SWIGGY/123", (Rule("SWIGGY", "Office lunch"),)) == "Office lunch"


def test_a_rule_covers_only_the_exact_name() -> None:
    rule = (Rule("LANTERN", "Rent"),)
    assert categorise("LANTERN 4471", rule) == "Rent"
    assert categorise("LANTERN BOOKS 4471", rule) == UNCATEGORISED


def test_upi_merchant_is_the_payee_not_the_app_that_paid() -> None:
    line = "UPI/{}/Payment from PhonePe/HDFC BANK/412345678901"
    assert merchant_of(line.format("LANTERN BOOKS/lantern@ybl")) == "LANTERN BOOKS"
    assert merchant_of(line.format("412233/lantern.books@ybl")) == "LANTERN.BOOKS"
    assert merchant_of("UPI/PAYTM/123") == "PAYTM"


def test_upi_without_a_payee_is_not_a_merchant_or_a_person() -> None:
    for end in ("Paid via CRED", "payment on CRED", "Payment from PhonePe", "UPI"):
        line = f"UPI/MOB/412345678901/{end}"
        assert (merchant_of(line), categorise(line)) == (NO_PAYEE, UNCATEGORISED)
    assert categorise("UPI/MOB/412345678901/dinner") == UNCATEGORISED
    paid = [Charge(n, date(2026, n, 5), NO_PAYEE, D("99.00")) for n in range(1, 7)]
    assert by_merchant(paid) == {}


def test_merchant_name_drops_reference_numbers() -> None:
    assert merchant_of("BIGBASKET ORDER 884213") == "BIGBASKET ORDER"


# --- reconciliation ---------------------------------------------------------------


def test_card_reconciliation_from_worked_example() -> None:
    r = reconcile_card(
        previous_due=D("12000.00"),
        purchases=D("8450.75"),
        charges=D("236.00"),
        payments=D("12000.00"),
        credits=D("500.00"),
        total_due=D("8186.75"),
    )
    assert r.expected == D("8186.75") and r.verified


def test_card_reconciliation_shows_gap_when_it_fails() -> None:
    r = reconcile_card(
        previous_due=D("12000.00"),
        purchases=D("8450.75"),
        charges=D("236.00"),
        payments=D("12000.00"),
        credits=D("500.00"),
        total_due=D("8236.75"),
    )
    assert not r.verified and r.gap == D("50.00")


def test_bank_reconciliation() -> None:
    ok = reconcile_bank(D("1000.00"), D("1150.00"), [D("300.00"), D("-150.00")])
    bad = reconcile_bank(D("1000.00"), D("1160.00"), [D("300.00"), D("-150.00")])
    assert ok.verified and not bad.verified and bad.gap == D("10.00")


def test_reconciliation_without_totals_is_not_verified() -> None:
    r = reconcile_bank(None, None, [D("1.00")])
    assert not r.verified and r.reason


# --- waterfall --------------------------------------------------------------------


def test_waterfall_worked_example_adds_up() -> None:
    prev = [
        SpendRow("Groceries", "BIGBASKET", D("8000.00")),
        SpendRow("Dining", "SWIGGY", D("3200.00")),
        SpendRow("Subscriptions", "STREAMCO", D("1500.00")),
        SpendRow("Fuel", "HPCL", D("2000.00")),
    ]
    cur = [
        SpendRow("Groceries", "BIGBASKET", D("8000.00")),
        SpendRow("Groceries", "KIRANA", D("1250.50")),
        SpendRow("Dining", "SWIGGY", D("2800.00")),
        SpendRow("Subscriptions", "STREAMCO", D("1650.00")),
        SpendRow("Shopping", "ELECTRONICS MART", D("4000.00")),
    ]
    w = what_changed(prev, cur)
    assert w.prev_total == D("14700.00") and w.cur_total == D("17700.50")
    assert w.difference == D("3000.50")
    deltas = {s.category: s.delta for s in w.steps}
    assert deltas == {
        "Groceries": D("1250.50"),
        "Dining": D("-400.00"),
        "Subscriptions": D("150.00"),
        "Fuel": D("-2000.00"),
        "Shopping": D("4000.00"),
    }


@given(
    st.lists(
        st.tuples(
            st.sampled_from(["Groceries", "Dining", "Fuel", "Shopping", "Fees"]),
            st.sampled_from(["A", "B", "C"]),
            st.integers(min_value=0, max_value=10_000_000),
        ),
        max_size=30,
    ),
    st.lists(
        st.tuples(
            st.sampled_from(["Groceries", "Dining", "Fuel", "Shopping", "Fees"]),
            st.sampled_from(["A", "B", "C"]),
            st.integers(min_value=0, max_value=10_000_000),
        ),
        max_size=30,
    ),
)
def test_changes_always_sum_to_total_difference(prev_raw, cur_raw) -> None:
    prev = [SpendRow(c, m, D(v) / 100) for c, m, v in prev_raw]
    cur = [SpendRow(c, m, D(v) / 100) for c, m, v in cur_raw]
    w = what_changed(prev, cur)
    assert sum((s.delta for s in w.steps), D("0")) == w.difference
    for s in w.steps:
        assert sum(s.merchants.values(), D("0")) == s.delta


def test_random_ledger_reshuffle_keeps_difference_exact() -> None:
    rnd = Random(7)  # noqa: S311 - test data, not security
    rows = [SpendRow("Fuel", "HPCL", D(rnd.randint(1, 999999)) / 100) for _ in range(50)]
    w = what_changed(rows, rows[:20])
    assert w.difference == -sum((r.amount for r in rows[20:]), D("0"))


# --- coverage ---------------------------------------------------------------------


def test_partial_month_is_flagged_with_missing_account() -> None:
    stmts = {
        "bank-1234": [Period(date(2026, 11, 1), date(2026, 11, 30))],
        "card-9876": [Period(date(2026, 11, 1), date(2026, 11, 15))],
    }
    cov = coverage_for_month(2026, 11, stmts)
    assert not cov.complete and cov.missing_accounts == ("card-9876",)


def test_month_with_no_statements_is_never_complete() -> None:
    cov = coverage_for_month(2026, 11, {})
    assert not cov.complete


# --- regressions found in review ----------------------------------------------------


def test_shop_debit_never_pairs_with_an_equal_card_refund() -> None:
    shop = t(4, "POS SWIGGY", "-500.00", acct="bank-1234")
    refund = t(5, "AMAZON REFUND", "500.00")
    neft = t(4, "NEFT LANDLORD", "-500.00", acct="bank-1234")
    assert find_transfer_pairs([shop, refund], KINDS) == []
    assert find_transfer_pairs([neft, refund], KINDS) == []


def test_unmatched_card_payment_on_the_bank_side_is_not_spending() -> None:
    kind = classify(t(5, "NEFT-CARD PMT 9876", "-21450.00", acct="bank-1234"), BANK)
    assert kind == Kind.CARD_PAYMENT_UNMATCHED
    assert spending_amount(kind, D("-21450.00")) == 0


def test_emi_conversion_credit_cancels_the_purchase_so_only_instalments_count() -> None:
    rows = [
        t(1, "AMAZON PHONE", "-12000.00"),
        t(2, "EMI CONVERSION AMAZON", "12000.00"),
        t(3, "EMI 1/6 AMAZON", "-2040.00"),
    ]
    assert sum(spending_amount(classify(r, CARD), r.amount) for r in rows) == D("2040.00")


def test_card_cycles_together_cover_a_month() -> None:
    cycles = [
        Period(date(2026, 10, 15), date(2026, 11, 14)),
        Period(date(2026, 11, 15), date(2026, 12, 14)),
    ]
    assert coverage_for_month(2026, 11, {"card": cycles}).complete
    gap = [cycles[0], Period(date(2026, 11, 17), date(2026, 12, 14))]
    assert not coverage_for_month(2026, 11, {"card": gap}).complete


def test_people_are_told_apart_and_unclear_payees_are_not_guessed() -> None:
    assert merchant_of("UPI/RAHUL/99887") == "RAHUL"
    assert merchant_of("UPI/PRIYA/99887") == "PRIYA"
    assert categorise("UPI/LANTERN TRADERS/123") == UNCATEGORISED
    assert categorise("IMPS FROM CURRENT") == UNCATEGORISED  # RENT is not in CURRENT


def test_foreign_currency_stays_out_of_inr_totals() -> None:
    usd = Txn(date(2026, 11, 1), "HOTEL", D("-90.00"), account="card-9876", currency="USD")
    assert classify(usd, CARD) == Kind.FOREIGN
    assert spending_amount(Kind.FOREIGN, usd.amount) == 0


def test_same_day_repeat_is_flagged_and_a_far_one_is_not() -> None:
    def c(i: int, day: int, amount: str) -> Charge:
        return Charge(i, date(2026, 11, day), "UBER", D(amount))

    assert possible_duplicates([c(1, 3, "300"), c(2, 3, "300"), c(3, 9, "300")]) == {1, 2}


@pytest.mark.parametrize(
    ("text", "name", "hidden"),
    [
        ("FUEL SURCHARGE 1%", "Surcharges", True),
        ("CONVENIENCE FEE - RAIL", "Convenience and processing fees", True),
        ("EMI PROCESSING FEE", "Convenience and processing fees", True),
        ("SMS ALERT CHGS SEP26", "Bank account charges", True),
        ("NON MAINTENANCE OF AMB CHARGES", "Bank account charges", True),
        ("NACH RTN CHRG", "Bank account charges", True),
        ("ECS RETURN CHARGES", "Bank account charges", True),
        ("CASH ADVANCE FEE", "Cash withdrawal fees", True),
        ("FOREX MARKUP 3.5% ON USD 12.00", "Foreign currency charges", True),
        ("GST ON LATE PAYMENT FEE", "GST on charges", True),
        ("LATE PAYMENT CHARGES", "Late fees", False),
        ("CARD ANNUAL FEE", "Annual and joining fees", False),
        ("FINANCE CHARGES", "Interest", False),
        ("INTEREST CHARGED", "Interest", False),
        ("LATE-PAYMENT-FEE/9876", "Late fees", False),
        ("COFFEE HOUSE", None, None),
        ("GYM MEMBERSHIP FEE", None, None),
        ("ATM WDL 0023 MG ROAD", None, None),
        ("STATEMENT FURNITURE", None, None),
    ],
)
def test_fee_types(text: str, name: str | None, hidden: bool | None) -> None:
    found = fee_type(text)
    assert (found and found.name, found and found.hidden) == (name, hidden)
