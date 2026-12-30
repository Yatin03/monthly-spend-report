"""Generic table parser for CSV and Excel exports from any bank.

Finds the header row, maps columns to roles (date, description, debit, credit, amount,
Dr/Cr indicator, balance), and reads rows into signed Decimal transactions. The mapping
is a plain dict so the review screen can change it and the store can remember it.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from billdiff.core.dates import DateError, parse_date
from billdiff.core.money import MoneyError, parse_amount
from billdiff.core.types import Period, Txn

ROLES = ("date", "description", "debit", "credit", "amount", "drcr", "balance")
REQUIRED_ONE_OF = (("amount", "debit", "credit"),)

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
    "balance": ("closing balance", "running balance", "balance"),
}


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
    for role, words in _KEYWORDS.items():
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


def _cell(row: list[str], headers: list[str], name: str | None) -> str:
    if name is None:
        return ""
    try:
        idx = headers.index(name)
    except ValueError:
        return ""
    return row[idx].strip() if idx < len(row) else ""


def _to_date(value: str) -> date:
    return parse_date(value)


def _amount_or_none(text: str) -> Decimal | None:
    return parse_amount(text) if text else None


def parse_table(
    rows: list[list[str]], account: str, mapping: dict[str, str] | None = None
) -> TableResult:
    """Read rows into transactions. Raises TableError with the row number when a row is damaged."""
    if not rows:
        raise TableError("file is empty")
    if mapping:
        head_index = _row_with_headers(rows, set(mapping.values()))
    else:
        head_index = find_header_row(rows)
    headers = rows[head_index]
    mapping = mapping or auto_mapping(headers)
    missing = [r for r in ("date", "description") if r not in mapping]
    if missing or not any(r in mapping for r in ("amount", "debit", "credit")):
        raise TableError(f"cannot map columns; missing {missing or ['amount/debit/credit']}")
    for name in mapping.values():
        if name not in headers:
            raise TableError(f"mapped column {name!r} is not in the file")

    txns: list[Txn] = []
    balances: list[tuple[Decimal, Decimal | None]] = []
    for offset, row in enumerate(rows[head_index + 1 :], start=head_index + 2):
        if not any(c.strip() for c in row):
            continue
        raw_date = _cell(row, headers, mapping.get("date"))
        if not raw_date:
            continue  # totals or footer lines
        try:
            txn_date = _to_date(raw_date)
            desc = _cell(row, headers, mapping.get("description"))
            amount = _row_amount(row, headers, mapping)
            balance = _amount_or_none(_cell(row, headers, mapping.get("balance")))
        except (DateError, MoneyError, ValueError) as exc:
            raise TableError(f"damaged row {offset}: {exc}") from exc
        if amount is None:
            continue  # a dated line with no amount, such as a balance brought forward
        txns.append(Txn(txn_date, desc, amount, account=account))
        balances.append((amount, balance))

    if not txns:
        raise TableError("no transactions found")

    if txns[0].txn_date > txns[-1].txn_date:  # newest first: reverse for balance maths
        txns.reverse()
        balances.reverse()

    opening = closing = None
    if balances[0][1] is not None and balances[-1][1] is not None:
        opening = balances[0][1] - balances[0][0]  # type: ignore[operator]
        closing = balances[-1][1]

    period = Period(min(t.txn_date for t in txns), max(t.txn_date for t in txns))
    return TableResult(txns, period, opening, closing, mapping, header_signature(headers))


def _row_amount(row: list[str], headers: list[str], mapping: dict[str, str]) -> Decimal | None:
    debit = _amount_or_none(_cell(row, headers, mapping.get("debit")))
    credit = _amount_or_none(_cell(row, headers, mapping.get("credit")))
    if debit is not None or credit is not None:
        if debit is None and credit is None:
            return None
        return (credit or Decimal("0")) - abs(debit or Decimal("0"))
    raw = _cell(row, headers, mapping.get("amount"))
    if not raw:
        return None
    value = parse_amount(raw)
    indicator = _cell(row, headers, mapping.get("drcr")).upper()
    if indicator.startswith("D"):
        return -abs(value)
    if indicator.startswith("C"):
        return abs(value)
    return value


def excel_rows(data: bytes) -> list[list[str]]:
    """Read the first sheet of an .xlsx file into strings. Dates and numbers keep their value."""
    import io

    from openpyxl import load_workbook

    workbook = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    sheet = workbook.worksheets[0]
    rows: list[list[str]] = []
    for raw in sheet.iter_rows(values_only=True):
        rows.append([_excel_text(v) for v in raw])
    return rows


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
