from __future__ import annotations

import io
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from monthly_spend_report.core.reconcile import reconcile_bank
from monthly_spend_report.core.types import AccountKind
from monthly_spend_report.parsers import UnsupportedFile, parse_file
from monthly_spend_report.parsers.table import (
    TableError,
    auto_mapping,
    header_signature,
    parse_table,
)

FIX = Path(__file__).parent / "fixtures"
D = Decimal


def load(name: str, kind: AccountKind = AccountKind.BANK, mapping=None):  # type: ignore[no-untyped-def]
    return parse_file(
        name,
        (FIX / name).read_bytes(),
        account_key="acct-1",
        account_label="Demo Bank A",
        kind=kind,
        last4="1234",
        mapping=mapping,
    )


def test_bank_csv_parses_signs_and_balances() -> None:
    st = load("demo_bank_a.csv")
    amounts = [t.amount for t in st.txns]
    assert amounts == [D("90000.00"), D("-649.00"), D("-21450.00"), D("-2000.00")]
    assert st.period.start == date(2026, 11, 1) and st.period.end == date(2026, 11, 10)
    rec = reconcile_bank(st.opening, st.closing, amounts)
    assert st.opening == D("10000.00") and rec.verified


def test_card_csv_dr_cr_indian_grouping_and_refund_sign() -> None:
    st = load("demo_card_a.csv", AccountKind.CARD)
    assert [t.amount for t in st.txns] == [D("-123456.78"), D("-412.00"), D("500.00")]
    assert st.txns[0].txn_date == date(2026, 11, 4)
    assert st.txns[-1].description == "ELECTRONICS MART REFUND"
    assert st.opening is None  # card CSV has no balances, so it cannot be verified


def test_totals_and_blank_rows_are_skipped() -> None:
    st = load("demo_card_a.csv", AccountKind.CARD)
    assert len(st.txns) == 3


def test_damaged_row_reports_its_line_number() -> None:
    with pytest.raises(TableError, match="damaged row 3"):
        load("damaged_card.csv", AccountKind.CARD)


def test_mapping_can_be_overridden_for_unknown_headers() -> None:
    rows = [["When", "What", "Money"], ["04/11/2026", "SHOP", "-150.00"]]
    result = parse_table(
        rows, account="a", mapping={"date": "When", "description": "What", "amount": "Money"}
    )
    assert result.txns[0].amount == D("-150.00")


def test_auto_mapping_finds_bank_and_card_columns() -> None:
    assert auto_mapping(
        ["Date", "Narration", "Withdrawal Amt.", "Deposit Amt.", "Closing Balance"]
    ) == {
        "date": "Date",
        "description": "Narration",
        "debit": "Withdrawal Amt.",
        "credit": "Deposit Amt.",
        "balance": "Closing Balance",
    }


def test_header_signature_is_stable_and_case_insensitive() -> None:
    assert header_signature(["Date", "Narration"]) == header_signature(["date ", " NARRATION"])


def test_excel_file_is_read() -> None:
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    assert ws is not None
    ws.append(["Txn Date", "Particulars", "Debit", "Credit"])
    ws.append([date(2026, 11, 3), "UPI/RAHUL/123", 300.5, None])
    ws.append([date(2026, 11, 4), "IMPS FROM SAVINGS", None, 1000])
    buf = io.BytesIO()
    wb.save(buf)
    st = parse_file(
        "stmt.xlsx",
        buf.getvalue(),
        account_key="a",
        account_label="X",
        kind=AccountKind.BANK,
        last4="0000",
    )
    assert [t.amount for t in st.txns] == [D("-300.5"), D("1000")]


@pytest.mark.parametrize(
    ("name", "data", "message"),
    [
        ("statement.pdf", b"%PDF-1.7 fake", "damaged"),
        ("photo.jpg", b"\xff\xd8\xff", "unsupported file type"),
        ("blob.csv", b"Date,\x00\x01", "binary"),
        ("big.csv", b"x" * (11 * 1024 * 1024), "larger than 10 MB"),
    ],
)
def test_unsafe_or_unsupported_files_are_refused(name: str, data: bytes, message: str) -> None:
    with pytest.raises(UnsupportedFile, match=message):
        parse_file(
            name, data, account_key="a", account_label="X", kind=AccountKind.BANK, last4="0000"
        )


def test_empty_file_is_damaged_not_crashing() -> None:
    with pytest.raises(TableError):
        parse_file(
            "e.csv", b"", account_key="a", account_label="X", kind=AccountKind.BANK, last4="0000"
        )


def parse(text: str, kind: AccountKind = AccountKind.CARD, name: str = "a.csv"):  # type: ignore[no-untyped-def]
    return parse_file(
        name, text.encode(), account_key="a", account_label="X", kind=kind, last4="0000"
    )


def test_card_export_with_plain_positive_purchases() -> None:
    st = parse(
        "Date,Description,Amount\n01/11/2026,SHOP,450.00\n02/11/2026,CAFE,90.00\n"
        "03/11/2026,PAYMENT RECEIVED,500.00 Cr\n"
    )
    assert [t.amount for t in st.txns] == [D("-450.00"), D("-90.00"), D("500.00")]


def test_preamble_and_footer_lines_do_not_break_a_file() -> None:
    st = parse(
        "Name,R Demo\nDate,Narration,Withdrawal,Deposit,Balance\n*****,,,,\n"
        "01/11/2026,SHOP,50.00,,950.00\nStatement summary,,,,\n",
        AccountKind.BANK,
    )
    assert len(st.txns) == 1 and st.skipped_rows == 2 and st.opening == D("1000.00")


def test_newest_first_rows_on_one_day_still_reconcile() -> None:
    st = parse(
        "Date,Narration,Withdrawal,Deposit,Balance\n"
        "01/11/2026,B,30.00,,920.00\n01/11/2026,A,50.00,,950.00\n",
        AccountKind.BANK,
    )
    assert reconcile_bank(st.opening, st.closing, [t.amount for t in st.txns]).verified
    assert st.opening == D("1000.00")


def test_long_numbers_keep_only_their_last_four_digits() -> None:
    st = parse("Date,Description,Amount\n01/11/2026,TO 4111 1111 1111 1234 / 9876543210,-5.00\n")
    assert st.txns[0].description == "TO ••1234 / ••3210"


def test_currency_column_is_ignored_when_the_inr_amount_is_printed() -> None:
    foreign = parse("Date,Description,Amount,Currency\n01/11/2026,HOTEL,-90.00,USD\n")
    printed = parse("Date,Description,Amount (INR),Currency\n01/11/2026,HOTEL,-7500.00,USD\n")
    assert foreign.txns[0].currency == "USD" and printed.txns[0].currency == "INR"


def test_damaged_excel_is_an_error_not_a_crash() -> None:
    with pytest.raises(TableError, match="damaged"):
        parse("not a zip", name="a.xlsx")
