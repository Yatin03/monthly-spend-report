"""Turn an uploaded file into a ParsedStatement. Files are untrusted: limits, no code run."""

from __future__ import annotations

import csv
import io
from collections.abc import Callable
from dataclasses import replace

from monthly_spend_report.core.types import AccountKind, ParsedStatement
from monthly_spend_report.parsers import identify
from monthly_spend_report.parsers.table import (
    TableError,
    auto_mapping,
    excel_rows,
    header_index,
    header_signature,
    parse_table,
)

MAX_BYTES = 10 * 1024 * 1024
MAX_ROWS = 100_000


class UnsupportedFile(ValueError):
    """Not a file type or layout Monthly Spend Report can read yet."""


class KindNeeded(ValueError):
    """The file does not say whether it is a bank account or a credit card."""


def is_pdf(data: bytes) -> bool:
    return b"%PDF-" in data[:1024]


def decode_text(data: bytes) -> str:
    if b"\x00" in data[:4096]:
        raise UnsupportedFile("this looks like a binary file, not CSV text")
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise UnsupportedFile("text encoding not recognised")


def guess_delimiter(text: str) -> str:
    sample = text[:4096]
    counts = {d: sample.count(d) for d in (",", ";", "\t", "|")}
    best = max(counts, key=lambda d: counts[d])
    return best if counts[best] > 0 else ","


def csv_rows(text: str) -> list[list[str]]:
    try:
        rows = list(csv.reader(io.StringIO(text), delimiter=guess_delimiter(text)))
    except csv.Error as exc:
        raise UnsupportedFile("the CSV text is damaged") from exc
    if len(rows) > MAX_ROWS:
        raise UnsupportedFile(f"more than {MAX_ROWS} rows")
    return rows


def read_rows(filename: str, data: bytes, password: str = "") -> list[list[str]]:
    """Read a CSV, text, Excel or PDF file into rows of strings."""
    return _read(filename, data, password)[0]


def _read(filename: str, data: bytes, password: str) -> tuple[list[list[str]], list[list[str]]]:
    """(the table, the lines around it). Only a PDF has the second part."""
    if len(data) > MAX_BYTES:
        raise UnsupportedFile("file is larger than 10 MB")
    name = filename.lower()
    if is_pdf(data):
        # Imported here because these two build on this module, and pdfplumber is slow to load.
        from monthly_spend_report.parsers.pdf import read_pages
        from monthly_spend_report.parsers.pdftable import pdf_table

        return pdf_table(read_pages(data, password), filename)
    if name.endswith(".xlsx"):
        return excel_rows(data, MAX_ROWS), []
    if name.endswith((".csv", ".txt")):
        return csv_rows(decode_text(data)), []
    raise UnsupportedFile("unsupported file type; use CSV, XLSX or PDF")


def parse_file(
    filename: str,
    data: bytes,
    *,
    account_key: str = "new",
    account_label: str = "",
    kind: AccountKind | None = None,
    last4: str = "",
    mapping: dict[str, str] | None = None,
    remembered: Callable[[str], dict[str, str] | None] | None = None,
    password: str = "",
) -> ParsedStatement:
    """Parse one uploaded file. What is not given is read from the file.

    `remembered` looks up a saved mapping by header signature.
    """
    rows, around = _read(filename, data, password)
    if mapping is None and remembered is not None:
        found = (remembered(header_signature(row)) for row in rows[:40])
        mapping = next((m for m in found if m), None)
    if not rows:
        raise TableError("the file is empty")
    head = header_index(rows, mapping)
    above = around + rows[:head]
    kind = kind or identify.find_kind(filename, above, mapping or auto_mapping(rows[head]))
    if kind is None:
        raise KindNeeded("this file does not say whether it is a bank account or a credit card")
    result = parse_table(rows, account_key, mapping, is_card=kind == AccountKind.CARD)
    lines = above + result.loose
    if kind == AccountKind.CARD:
        previous_due, total_due, due_date = identify.find_dues(lines)
    else:
        previous_due = total_due = due_date = None
        opening, closing = identify.find_balances(lines)
        if result.opening is not None:
            result = replace(
                result,
                opening=result.opening if opening is None else opening,
                closing=result.closing if closing is None else closing,
            )
    bank = identify.find_bank(filename, above, result.loose)
    return ParsedStatement(
        account_label=account_label or identify.default_name(bank, kind),
        kind=kind,
        last4=last4 or identify.find_last4(filename, above),
        period=identify.find_period(lines, result.period) or result.period,
        txns=result.txns,
        opening=result.opening,
        closing=result.closing,
        mapping=result.mapping,
        signature=result.signature,
        headers=result.headers,
        skipped_rows=result.skipped_rows,
        previous_due=previous_due,
        total_due=total_due,
        due_date=due_date,
    )
