"""Whole fictional statements in the layouts Indian banks use: what is read, and what is shown."""

from __future__ import annotations

import io
import json
from collections.abc import Sequence
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook
from pypdf import PdfReader, PdfWriter

from monthly_spend_report import service
from monthly_spend_report.core.types import AccountKind, ParsedStatement, Period, hide_numbers
from monthly_spend_report.fakepdf import write_pdf
from monthly_spend_report.parsers import KindNeeded, parse_file
from monthly_spend_report.parsers.pdf import Page, Word
from monthly_spend_report.parsers.table import TableError
from monthly_spend_report.store.repo import Repo
from monthly_spend_report.web.app import create_app

D = Decimal
NOV = Period(date(2026, 11, 1), date(2026, 11, 30))
RIGHT, WRONG = {"password": "open sesame"}, {"password": "nope"}
URL = "http://127.0.0.1:47831"
Line = list[tuple[float, str]]  # x of the left edge, or minus the right edge for a number


def pdf(*pages: list[tuple[float, Line]]) -> bytes:
    out = []
    for page in pages:
        words = []
        for y, line in page:
            for x, text in line:
                parts = text.split()
                width = sum(4.5 * len(p) for p in parts) + 2.5 * (len(parts) - 1)
                at = x if x >= 0 else -x - width
                for p in parts:
                    words.append(Word(p, at, at + 4.5 * len(p), y, y + 9))
                    at += 4.5 * len(p) + 2.5
        out.append(Page(600, 800, words))
    return write_pdf(out)


HDFC_HEAD: Line = [
    (30, "Date"),
    (90, "Narration"),
    (270, "Chq./Ref.No."),
    (335, "Value Dt"),
    (385, "Withdrawal Amt."),
    (460, "Deposit Amt."),
    (520, "Closing Balance"),
]


def hdfc() -> bytes:
    """Wrapped narrations under the first line, a header on each page, a summary at the end."""

    def row(day: str, text: str, out: str, into: str, balance: str) -> Line:
        cells: Line = [(30, day), (72, text), (270, "0000123456"), (335, day)]
        return cells + [(-x, v) for x, v in ((450, out), (515, into), (588, balance)) if v]

    first = [
        (30, [(30, "HDFC BANK LTD"), (330, "Account No : 50100123456789 PRIME")]),
        (45, [(30, "MR RAHUL FICTIONAL"), (330, "RTGS/NEFT IFSC : HDFC0009999")]),
        (60, [(30, "From : 01/11/2026 To : 30/11/2026")]),
        (90, HDFC_HEAD),
        (105, row("02/11/26", "UPI-LANTERN CAFE-9876543210@", "450.00", "", "9,550.00")),
        (115, [(72, "OKICICI-ICIC0000001-PAYMENT")]),
        (125, [(72, "FROM PHONE 12.50")]),
        (140, row("05/11/26", "NEFT CR-ACME LABS-SALARY", "", "1,00,000.00", "1,09,550.00")),
        (700, [(30, "HDFC BANK LIMITED"), (90, "*Closing balance includes funds on hold")]),
        (712, [(250, "Page No .: 1")]),
    ]
    second = [
        (30, [(30, "HDFC BANK LTD"), (330, "Account No : 50100123456789 PRIME")]),
        (90, HDFC_HEAD),
        (105, row("09/11/26", "LANTERN BOOKS 221", "1,250.50", "", "1,08,299.50")),
        (130, [(30, "STATEMENT SUMMARY :-")]),
        (145, [(30, "Opening Balance"), (150, "Debits"), (300, "Closing Bal")]),
        (158, [(30, "10,000.00"), (150, "1,700.50"), (300, "1,08,299.50")]),
    ]
    return pdf(first, second)


def idfc() -> bytes:
    """A header on two lines, dates with month names, an opening balance row."""
    return pdf(
        [
            (30, [(30, "STATEMENT OF ACCOUNT"), (400, "IDFC FIRST Bank")]),
            (45, [(30, "ACCOUNT NUMBER"), (140, ": 10012345678")]),
            (57, [(30, "STATEMENT PERIOD"), (140, ": 01-NOV-2026 TO 30-NOV-2026")]),
            (90, [(30, "Transaction"), (95, "Value"), (380, "Debit"), (450, "Credit")]),
            (95, [(160, "Particulars"), (310, "Cheque"), (530, "Balance")]),
            (100, [(30, "Date"), (95, "Date"), (310, "No.")]),
            (115, [(160, "Opening Balance"), (-565, "5,000.00")]),
            (130, [(30, "03-Nov-2026"), (95, "03-Nov-2026"), (160, "UPI/DR/123456/LANTERN")]),
            (130, [(-400, "500.00"), (-565, "4,500.00")]),
            (140, [(160, "MART/HDFC/food")]),
            (155, [(30, "30-Nov-2026"), (95, "30-Nov-2026"), (160, "MONTHLY INTEREST")]),
            (155, [(-480, "25.00"), (-565, "4,525.00")]),
            (400, [(30, "This is a system generated statement and needs no signature")]),
        ]
    )


def icici() -> bytes:
    """A serial number first, and narrations centred above and below the date."""
    head: Line = [(30, "S No."), (60, "Value Date"), (125, "Transaction Date")]
    head += [(215, "Transaction Remarks"), (370, "Withdrawal Amount (INR)")]
    return pdf(
        [
            (30, [(30, "Statement of Transactions in Savings Account 000401234567")]),
            (45, [(30, "period November 01, 2026 - November 30, 2026"), (400, "ICICI Bank")]),
            (90, head + [(484, "Deposit (INR)"), (550, "Balance")]),
            (108, [(215, "UPI/LANTERN/Tea and")]),
            (113, [(30, "1"), (60, "04.11.2026"), (125, "04.11.2026"), (-440, "20.00")]),
            (113, [(-585, "980.00")]),
            (118, [(215, "snacks/YES BANK")]),
            (134, [(215, "NEFT-ACME LABS-long")]),
            (139, [(30, "2"), (60, "06.11.2026"), (125, "06.11.2026"), (-525, "100.00")]),
            (139, [(-585, "1,080.00")]),
            (144, [(215, "reference text")]),
        ]
    )


def kotak() -> bytes:
    """One column for money out and in, with (Dr) or (Cr) on every amount."""
    head: Line = [(30, "Date"), (100, "Narration"), (380, "Withdrawal (Dr)/ Deposit (Cr)")]
    return pdf(
        [
            (30, [(30, "Kotak Mahindra Bank"), (300, "Account No. 7712345678")]),
            (90, [*head, (540, "Balance")]),
            (105, [(30, "02-11-2026"), (100, "LANTERN TEA"), (-500, "40.00(Dr)")]),
            (105, [(-585, "960.00(Cr)")]),
            (120, [(30, "03-11-2026"), (100, "REFUND TEA"), (-500, "40.00(Cr)")]),
            (120, [(-585, "1,000.00(Cr)")]),
        ]
    )


def card() -> bytes:
    """Dues printed under their labels, a masked number, a second page with no header."""
    return pdf(
        [
            (30, [(30, "Axis Bank Credit Card Statement")]),
            (45, [(30, "Card No: 4321 56XX XXXX 9876")]),
            (60, [(30, "Statement Period 01/11/2026 - 30/11/2026")]),
            (75, [(30, "Previous Balance"), (180, "Total Payment Due"), (400, "Payment Due Date")]),
            (88, [(30, "1,000.00 Dr"), (180, "640.00 Dr"), (400, "20/12/2026")]),
            (120, [(30, "Date"), (110, "Transaction Details"), (500, "Amount (Rs.)")]),
            (135, [(30, "04/11/2026"), (110, "LANTERN CAFE, BENGALURU"), (-550, "600.00 Dr")]),
        ],
        [
            (40, [(30, "10/11/2026"), (110, "PAYMENT RECEIVED"), (-550, "1,000.00 Cr")]),
            (55, [(30, "12/11/2026"), (110, "LANTERN BOOKS"), (-550, "40.00 Dr")]),
        ],
    )


def amounts(st: ParsedStatement) -> list[Decimal]:
    return [t.amount for t in st.txns]


@pytest.mark.parametrize(
    ("data", "name", "last4", "period", "expected"),
    [
        (hdfc(), "HDFC Bank", "6789", NOV, ["-450", "100000", "-1250.50"]),
        (idfc(), "IDFC FIRST Bank", "5678", NOV, ["-500", "25"]),
        (icici(), "ICICI Bank", "4567", NOV, ["-20", "100"]),
        (
            kotak(),
            "Kotak Mahindra Bank",
            "5678",
            Period(date(2026, 11, 2), date(2026, 11, 3)),
            ["-40", "40"],
        ),
        (card(), "Axis credit card", "9876", NOV, ["-600", "1000", "-40"]),
    ],
    ids=["hdfc", "idfc", "icici", "kotak", "card"],
)
def test_pdf_layouts(
    repo: Repo, data: bytes, name: str, last4: str, period: Period, expected: list[str]
) -> None:
    review = service.review_import(repo, filename="Account-Statement.pdf", data=data)
    st = review.parsed
    assert (st.account_label, st.last4, st.period) == (name, last4, period)
    assert amounts(st) == [D(x) for x in expected]
    assert review.reconciliation.verified


def test_wrapped_descriptions_stay_with_their_transaction() -> None:
    texts = [t.description for t in parse_file("a.pdf", hdfc()).txns]
    assert texts[0].endswith("@ OKICICI-ICIC0000001-PAYMENT FROM PHONE 12.50")
    assert texts[1:] == ["NEFT CR-ACME LABS-SALARY", "LANTERN BOOKS 221"]
    texts = [t.description for t in parse_file("a.pdf", idfc()).txns]
    assert texts == ["UPI/DR/123456/LANTERN MART/HDFC/food", "MONTHLY INTEREST"]
    texts = [t.description for t in parse_file("a.pdf", icici()).txns]
    assert texts == ["UPI/LANTERN/Tea and snacks/YES BANK", "NEFT-ACME LABS-long reference text"]


def test_a_row_missing_at_the_end_is_noticed(repo: Repo) -> None:
    """The printed closing balance is used, not the last row's, or a lost row would verify."""
    text = (
        "Date,Narration,Debit,Credit,Balance\n01/11/2026,TEA,10.00,,90.00\n"
        ",Closing Balance,,,40.00\n"
    )
    review = service.review_import(repo, filename="a.csv", data=text.encode())
    assert not review.reconciliation.verified and review.reconciliation.gap == D("-50.00")


def test_pdf_without_a_table_says_so() -> None:
    with pytest.raises(TableError, match="no table"):
        parse_file("a.pdf", pdf([(30, [(30, "Dear customer, your statement is ready")])]))


def idfc_excel(rows: Sequence[Sequence[object]] = ()) -> bytes:
    wb = Workbook()
    ws = wb.active
    assert ws is not None
    for row in (
        ["STATEMENT OF ACCOUNT"],
        ["CUSTOMER NAME", "MR RAHUL FICTIONAL"],
        ["ACCOUNT NUMBER", "10012345678"],
        ["STATEMENT PERIOD", "01-NOV-2026 TO 30-NOV-2026"],
        [],
        ["Transaction Date", "Value Date", "Particulars", "Cheque No.", "Debit", "Credit"]
        + ["Balance"],
        *(rows or [["03-Nov-2026", "03-Nov-2026", "UPI/HDFC/TEA", None, 500, None, 4500.0]]),
        ["Total number of Debits", 1],
        ["Registered office: 7 Nowhere Road, Chennai 600031"],
    ):
        ws.append(row)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def test_excel_statement_names_itself(repo: Repo) -> None:
    name = "IDFCFIRSTBankstatement_10012345678_120512345.xlsx"
    st = service.review_import(repo, filename=name, data=idfc_excel()).parsed
    assert (st.account_label, st.kind, st.last4) == ("IDFC FIRST Bank", AccountKind.BANK, "5678")
    assert st.period == NOV and amounts(st) == [D("-500")]


def test_the_bank_is_never_taken_from_a_narration(repo: Repo) -> None:
    text = "Date,Narration,Debit,Credit,Balance\n01/11/2026,NEFT HDFC BANK,10,,90\n"
    review = service.review_import(repo, filename="a.csv", data=text.encode())
    assert review.parsed.account_label == "Bank account"


def test_a_time_in_the_file_name_is_not_an_account_number() -> None:
    text = b"Date,Narration,Debit,Credit,Balance\n01/11/2026,TEA,10,,90\n"
    assert parse_file("statement_20261201103015.csv", text).last4 == ""


def test_type_is_asked_when_the_file_does_not_say() -> None:
    text = b"Date,Narration,Amount\n01/11/2026,TEA,10\n"
    with pytest.raises(KindNeeded):
        parse_file("a.csv", text)
    assert parse_file("a.csv", text, kind=AccountKind.CARD).txns[0].amount == D("-10")


# --- which account a file belongs to ----------------------------------------------------


def plain(number: str, day: int) -> bytes:
    top = f"HDFC Bank,,,,\nAccount No,{number},,,\n" if number else "HDFC Bank,,,,\n"
    return f"{top}Date,Narration,Debit,Credit,Balance\n{day:02}/11/2026,TEA,10,,90\n".encode()


def test_accounts_are_matched_across_files(repo: Repo) -> None:
    def add(number: str, day: int, **more: str) -> str:
        review = service.review_import(repo, filename="a.csv", data=plain(number, day), **more)  # type: ignore[arg-type]
        service.save_review(repo, review)
        return review.parsed.account_label

    assert add("", 1) == "HDFC Bank"  # no number in the file
    assert add("50100123456789", 2) == "HDFC Bank"  # the same account, and now it is known
    assert add("50100123456789", 3) == "HDFC Bank"
    assert add("50100999990000", 4) == "HDFC Bank 2"
    assert [a.label for a in repo.accounts()] == ["HDFC Bank", "HDFC Bank 2"]
    assert add("50100999990000", 5, account_label="Joint") == "Joint"  # renamed, not a third
    assert [a.label for a in repo.accounts()] == ["HDFC Bank", "Joint"]
    assert add("50100999990000", 6, account_label="HDFC Bank") == "HDFC Bank"  # the user decides
    assert [s.account_id for s in repo.statements()] == [1, 1, 1, 2, 2, 1]


def test_choosing_an_account_never_takes_another_accounts_number(repo: Repo) -> None:
    for data, name in (
        (plain("50100123456789", 1), "Salary"),
        (plain("", 2), "Joint"),
        (plain("50100123456789", 3), "Joint"),
    ):
        review = service.review_import(repo, filename="a.csv", data=data, account_label=name)
        service.save_review(repo, review)
    assert [(a.label, a.number_known) for a in repo.accounts()] == [
        ("Salary", True),
        ("Joint", False),
    ]


def test_new_files_reviewed_together_join_one_account(repo: Repo) -> None:
    data = [plain("", 1), plain("50100123456789", 2), plain("", 3)]
    for review in [service.review_import(repo, filename="a.csv", data=d) for d in data]:
        service.save_review(repo, review)
    assert len(repo.accounts()) == 1 and len(repo.ledger()) == 3


# --- nothing shows a number --------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "shown"),
    [
        ("NEFT-CARD PMT ••9876", "NEFT-CARD PMT"),
        ("UPI/9876543210@okbank/TEA", "UPI/@okbank/TEA"),
        ("PAYMENT TO XX1234 THANKS", "PAYMENT TO THANKS"),
        ("4321 56XX XXXX 9876 TEA", "TEA"),
        ("4321XXXXXXXX9876", "Number hidden"),
        ("CREDIT CARD NO. 9876", "CREDIT CARD"),
        ("A/C ENDING 1234 INTEREST", "A/C ENDING INTEREST"),
        ("LANTERN  BOOKS 221", "LANTERN  BOOKS 221"),
        ("EXXON 2026", "EXXON 2026"),
        ("Amount (INR)", "Amount (INR)"),
    ],
)
def test_hide_numbers(text: str, shown: str) -> None:
    assert hide_numbers(text) == shown


def locked(data: bytes) -> bytes:
    writer = PdfWriter(clone_from=PdfReader(io.BytesIO(data)))
    writer.encrypt("open sesame", algorithm="AES-256")
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def test_api_never_sends_a_number_and_asks_for_a_password(
    repo: Repo, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    client = TestClient(create_app(repo, port=47831, static_dir=tmp_path), base_url=URL)

    def post(path: str, **body: object) -> dict[str, object]:
        out = client.post(f"/api/import/{path}", headers={"x-spend-report": "1"}, **body)  # type: ignore[arg-type]
        assert out.status_code == 200, out.text
        seen.append(out.text)
        return dict(out.json())

    def review(name: str, data: bytes, **form: str) -> dict[str, object]:
        return post("review", files={"file": (name, data)}, data=form)

    seen: list[str] = []
    data = locked(card())
    assert review("card.pdf", data) == {"status": "needs_password", "wrong": False}
    assert review("card.pdf", data, **WRONG)["wrong"] is True
    opened = review("card.pdf", data, **RIGHT)
    assert (opened["account"], opened["kind"]) == ("Axis credit card", "card")
    assert (opened["total_due"], opened["due_date"]) == ("640.00", "2026-12-20")
    cleared = review("card.pdf", data, **RIGHT, corrected="true")
    assert cleared["total_due"] == "" and cleared["verified"] is False
    bank = review("50100123456789.pdf", hdfc())
    review("odd.csv", b"When,What,Money\n04/11/2026,TO 9876543210,-5\n")
    excel = [["04-Nov-2026", "", "CARD 4321XXXXXXXX9876", "", "x", "", ""]]
    review("bad.xlsx", idfc_excel(excel))
    post("commit", json={"tokens": [opened["token"], bank["token"]]})
    for path in ("meta", "transactions", "checks", "accounts", "recurring", "export.csv"):
        seen.append(client.get(f"/api/{path}").text)
    text = "\n".join(seen)
    for secret in ("6789", "9876", "3210", "5678", "last4", "••", "sesame", "nope"):
        assert secret not in text.replace(json.dumps(opened["token"]), ""), secret
    assert "sesame" not in caplog.text
    assert client.get("/api/transactions?q=3210").json()["rows"] == []


def spends(
    first: str,
    second: str,
    head: Line | None = None,
    amounts: tuple[str, str] = ("840.00", "1,410.00"),
    dues: str = "Statement Period : 25/12/2025 - 24/01/2026",
) -> bytes:
    page: list[tuple[float, Line]] = [(30, [(30, "Credit Card Statement")]), (45, [(30, dues)])]
    if head:
        page.append((100, head))
    page.append((116, [(30, first), (130, "LANTERN CAFE PUNE"), (-560, amounts[0])]))
    page.append((130, [(30, second), (130, "REFUND PAPER BOAT"), (-560, amounts[1]), (564, "Cr")]))
    return pdf(page)


USUAL: Line = [(30, "Date"), (130, "Transaction Details"), (510, "Amount")]


@pytest.mark.parametrize(
    ("first", "second"),
    [
        ("28 Dec", "02 Jan"),
        ("Dec 28", "Jan 02"),
        ("28/12", "02/01"),
        ("28-Dec", "02-Jan"),
        ("28 Dec, 2025", "02 Jan, 2026"),
        ("28 Dec '25", "02 Jan '26"),
        ("28Dec2025", "02Jan2026"),
    ],
)
def test_card_dates_without_a_year_or_oddly_printed(first: str, second: str) -> None:
    txns = parse_file("card.pdf", spends(first, second, USUAL)).txns
    assert [(t.txn_date, t.amount) for t in txns] == [
        (date(2025, 12, 28), D("-840.00")),
        (date(2026, 1, 2), D("1410.00")),
    ]


def test_a_missing_year_can_come_from_the_file_name_but_is_never_guessed() -> None:
    data = spends("28 Dec", "02 Jan", USUAL, dues="Thank you")
    txns = parse_file("Card_Statement_25Dec2025-24Jan2026.pdf", data).txns
    assert [t.txn_date for t in txns] == [date(2025, 12, 28), date(2026, 1, 2)]
    with pytest.raises(TableError):
        parse_file("card.pdf", data)


def test_whole_rupee_amounts_need_their_sign() -> None:
    data = spends("28/12/2025", "02/01/2026", USUAL, ("₹840", "₹1,410"))
    assert [t.amount for t in parse_file("card.pdf", data).txns] == [D("-840"), D("1410")]


@pytest.mark.parametrize("head", [None, [(30, "When"), (130, "Spends"), (510, "Value")]])
def test_rows_are_found_without_known_headings(head: Line | None) -> None:
    txns = parse_file("card.pdf", spends("28/12/2025", "02/01/2026", head)).txns
    assert [(t.description, t.amount) for t in txns] == [
        ("LANTERN CAFE PUNE", D("-840.00")),
        ("REFUND PAPER BOAT", D("1410.00")),
    ]


def test_two_amounts_on_a_row_without_headings_are_not_guessed() -> None:
    """One could be the balance, so nothing says which is the payment."""
    rows = [
        (
            100.0 + 14 * n,
            [(30.0, f"0{n}/01/2026"), (130.0, "TEA"), (-450.0, "5.00"), (-560.0, "9.00")],
        )
        for n in range(1, 5)
    ]
    with pytest.raises(TableError):
        parse_file("card.pdf", pdf([(30, [(30, "Credit Card Statement")]), *rows]))
