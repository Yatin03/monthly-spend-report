"""Generic table parser for CSV and Excel exports from any bank.

Finds the header row, maps columns to roles (date, description, debit, credit, amount,
Dr/Cr indicator, balance), and reads rows into signed Decimal transactions. The mapping
is a plain dict so the review screen can change it and the store can remember it.
"""

from __future__ import annotations

import hashlib
import io
import re
import zipfile
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from openpyxl import load_workbook

from monthly_spend_report.core.dates import DateError, parse_date
from monthly_spend_report.core.money import MoneyError, parse_amount
from monthly_spend_report.core.types import Period, Txn, mask_long_numbers

ROLES = ("date", "description", "debit", "credit", "amount", "drcr", "balance", "currency")
POSITIVE = "positive_means"  # "out" or "in": how to read a plain amount with no Dr/Cr
MAX_UNZIPPED = 200 * 1024 * 1024
ZERO = Decimal("0.00")

_KEYWORDS: dict[str, tuple[str, ...]] = {
    "date": (
        "transaction date",
        "txn date",
        "tran date",
        "transaction dt",
        "value date",
        "posting date",
        "date",
    ),
    "description": (
        "transaction remarks",
        "narration",
        "particulars",
        "description",
        "details",
        "remarks",
        "merchant",
        "transaction details",
    ),
    "debit": ("withdrawal amt", "withdrawal", "debit amount", "dr amount", "debit", "dr"),
    "credit": ("deposit amt", "deposit", "credit amount", "cr amount", "credit", "cr"),
    "amount": ("amount (inr)", "amount", "txn amount", "transaction amount"),
    "drcr": ("dr/cr", "cr/dr", "d/c", "type"),
    "currency": ("currency", "ccy"),
    "balance": ("closing balance", "running balance", "balance"),
}
_BOTH = re.compile(r"(?:withdrawal|debit).*(?:deposit|credit)")


class TableError(ValueError):
    """The file is damaged, empty, or its columns cannot be mapped."""


@dataclass(frozen=True, slots=True)
class TableResult:
    txns: list[Txn]
    period: Period
    opening: Decimal | None
    closing: Decimal | None
    mapping: dict[str, str]
    signature: str
    headers: list[str]
    skipped_rows: int
    loose: list[list[str]]  # the skipped lines after the header: totals and footers


def _norm(header: str) -> str:
    return re.sub(r"\s+", " ", header.strip().lower())


def header_signature(headers: list[str]) -> str:
    """Stable fingerprint of a header row, used to remember a column mapping."""
    joined = "|".join(_norm(h) for h in headers if h.strip())
    return hashlib.sha256(joined.encode()).hexdigest()


def auto_mapping(headers: list[str]) -> dict[str, str]:
    """Map roles to header names. Exact keyword matches first, then substring."""
    normalised = {_norm(h): h for h in headers if h and h.strip()}
    mapping: dict[str, str] = {}
    if both := next((h for n, h in normalised.items() if _BOTH.search(n)), None):
        mapping["amount"] = both  # one column for money out and in, with Dr or Cr on each row
    for role, words in _KEYWORDS.items():
        if role in mapping:
            continue
        for word in words:
            if word in normalised and normalised[word] not in mapping.values():
                mapping[role] = normalised[word]
                break
        else:
            for word in words:
                hit = next(
                    (
                        orig
                        for n, orig in normalised.items()
                        if word in n and orig not in mapping.values()
                    ),
                    None,
                )
                if hit is not None and len(word) > 3:
                    mapping[role] = hit
                    break
    return mapping


def find_header_row(rows: list[list[str]]) -> int:
    """Return the index of the first row that looks like a header (within 40 rows)."""
    for index, row in enumerate(rows[:40]):
        cells = [c for c in row if c.strip()]
        if len(cells) < 3:
            continue
        mapping = auto_mapping(row)
        if (
            "date" in mapping
            and "description" in mapping
            and ("amount" in mapping or "debit" in mapping or "credit" in mapping)
        ):
            return index
    raise TableError("no header row found with date, description and amount columns")


def _row_with_headers(rows: list[list[str]], wanted: set[str]) -> int:
    for index, row in enumerate(rows[:40]):
        if wanted <= set(row):
            return index
    raise TableError("the mapped column names are not in the first 40 rows")


def header_index(rows: list[list[str]], mapping: dict[str, str] | None) -> int:
    if mapping:
        return _row_with_headers(rows, {v for k, v in mapping.items() if k in ROLES})
    return find_header_row(rows)


def _cell(row: list[str], headers: list[str], name: str | None) -> str:
    if name is None:
        return ""
    try:
        idx = headers.index(name)
    except ValueError:
        return ""
    return row[idx].strip() if idx < len(row) else ""


def _amount_or_none(text: str) -> Decimal | None:
    return None if text in {"", "-", "\u2013", "\u2014"} else parse_amount(text)


def parse_table(
    rows: list[list[str]],
    account: str,
    mapping: dict[str, str] | None = None,
    *,
    is_card: bool = False,
) -> TableResult:
    """Read rows into transactions. Raises TableError with the row number when a row is damaged."""
    if not rows:
        raise TableError("file is empty")
    head_index = header_index(rows, mapping)
    headers = rows[head_index]
    mapping = dict(mapping or auto_mapping(headers))
    missing = [r for r in ("date", "description") if r not in mapping]
    if missing or not any(r in mapping for r in ("amount", "debit", "credit")):
        raise TableError(f"cannot map columns; missing {missing or ['amount/debit/credit']}")
    body = rows[head_index + 1 :]
    if is_card and "amount" in mapping and "drcr" not in mapping and POSITIVE not in mapping:
        mapping[POSITIVE] = _positive_means(body, headers, mapping)

    txns: list[Txn] = []
    balances: list[Decimal | None] = []
    loose: list[list[str]] = []
    no_amount = 0
    for number, row in enumerate(body, start=head_index + 2):
        if not any(c.strip() for c in row):
            continue
        raw_date = _cell(row, headers, mapping.get("date"))
        if not any(ch.isdigit() for ch in raw_date):
            loose.append(row)  # totals and footers; reconciliation catches a real loss
            continue
        try:
            txn_date = parse_date(raw_date)
        except DateError as exc:
            if not any(_cell(row, headers, mapping.get(r)) for r in ("amount", "debit", "credit")):
                loose.append(row)  # a footer with digits in it, such as an address
                continue
            raise TableError(f"damaged row {number}: {exc}") from exc
        try:
            amount = _row_amount(row, headers, mapping)
            balance = _amount_or_none(_cell(row, headers, mapping.get("balance")))
        except MoneyError as exc:
            raise TableError(f"damaged row {number}: {exc}") from exc
        if amount is None:
            no_amount += 1  # a dated line with no amount, such as a balance brought forward
            continue
        text = mask_long_numbers(_cell(row, headers, mapping.get("description")))
        currency = _currency(row, headers, mapping)
        txns.append(Txn(txn_date, text, amount, account=account, currency=currency))
        balances.append(balance)

    if not txns:
        raise TableError("no transactions found")

    amounts = [t.amount for t in txns]
    newest_first = txns[0].txn_date > txns[-1].txn_date
    if txns[0].txn_date == txns[-1].txn_date and not _chains(amounts, balances):
        newest_first = _chains(amounts[::-1], balances[::-1])
    if newest_first:
        txns.reverse()
        balances.reverse()

    first, closing = balances[0], balances[-1]
    opening = None if first is None or closing is None else first - txns[0].amount
    period = Period(min(t.txn_date for t in txns), max(t.txn_date for t in txns))
    return TableResult(
        txns=txns,
        period=period,
        opening=opening,
        closing=None if opening is None else closing,
        mapping=mapping,
        signature=header_signature(headers),
        headers=[h for h in headers if h.strip()],
        skipped_rows=len(loose) + no_amount,
        loose=loose,
    )


def _chains(amounts: list[Decimal], balances: list[Decimal | None]) -> bool:
    """True when each printed balance follows from the one before it."""
    pairs = zip(balances, balances[1:], amounts[1:], strict=False)
    return all(a is not None and b is not None and a + amt == b for a, b, amt in pairs)


def _positive_means(body: list[list[str]], headers: list[str], mapping: dict[str, str]) -> str:
    """Card exports differ: most lines are purchases, so the commoner plain sign means money out."""
    cells = [_cell(r, headers, mapping["amount"]) for r in body]
    plain = [c for c in cells if c and not _marked(c)]
    negatives = sum(1 for c in plain if c.startswith(("-", "\u2212", "(")))
    return "out" if len(plain) - negatives > negatives else "in"


def _marked(amount: str) -> bool:
    return amount.lower().rstrip(").").endswith(("cr", "dr"))


def _currency(row: list[str], headers: list[str], mapping: dict[str, str]) -> str:
    """The row's currency, unless the amount column is already printed in INR."""
    code = _cell(row, headers, mapping.get("currency")).upper()
    if not code or "INR" in mapping.get("amount", "").upper():
        return "INR"
    return "INR" if code in {"INR", "RS", "RS.", "\u20b9"} else code[:3]


def _row_amount(row: list[str], headers: list[str], mapping: dict[str, str]) -> Decimal | None:
    debit = _amount_or_none(_cell(row, headers, mapping.get("debit")))
    credit = _amount_or_none(_cell(row, headers, mapping.get("credit")))
    if debit is not None or credit is not None:
        return abs(credit or ZERO) - abs(debit or ZERO)
    raw = _cell(row, headers, mapping.get("amount"))
    if not raw:
        return None
    value = parse_amount(raw)
    indicator = _cell(row, headers, mapping.get("drcr")).upper()
    if indicator.startswith("D"):
        return -abs(value)
    if indicator.startswith("C"):
        return abs(value)
    has_suffix = _marked(raw)
    return -value if mapping.get(POSITIVE) == "out" and not has_suffix else value


def excel_rows(data: bytes, max_rows: int = 100_000) -> list[list[str]]:
    """Read the first sheet of an .xlsx file into strings. Refuses damaged files and zip bombs."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            if sum(f.file_size for f in archive.infolist()) > MAX_UNZIPPED:
                raise TableError("the Excel file is too large once unpacked")
        workbook = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        rows: list[list[str]] = []
        sheet = workbook.worksheets[0]
        sheet.reset_dimensions()  # some banks write a wrong size, which would hide rows
        for raw in sheet.iter_rows(values_only=True):
            if len(rows) >= max_rows:
                raise TableError(f"more than {max_rows} rows")
            rows.append([_excel_text(v) for v in raw])
        return rows
    except TableError:
        raise
    except Exception as exc:  # openpyxl raises many types on damaged input
        raise TableError("the Excel file is damaged or password-protected") from exc


def _excel_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, float | int):
        return str(Decimal(str(value)))
    return str(value)
