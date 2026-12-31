"""Turn an uploaded file into a ParsedStatement. Files are untrusted: limits, no code run."""

from __future__ import annotations

import csv
import io
from collections.abc import Callable

from billdiff.core.types import AccountKind, ParsedStatement
from billdiff.parsers.table import excel_rows, header_signature, parse_table

MAX_BYTES = 10 * 1024 * 1024
MAX_ROWS = 100_000


class UnsupportedFile(ValueError):
    """Not a file type or layout BillDiff can read yet."""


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


def read_rows(filename: str, data: bytes) -> list[list[str]]:
    """Read a CSV, text or Excel file into rows of strings."""
    if len(data) > MAX_BYTES:
        raise UnsupportedFile("file is larger than 10 MB")
    name = filename.lower()
    if is_pdf(data):
        raise UnsupportedFile("PDF statements cannot be imported yet")
    if name.endswith(".xlsx"):
        return excel_rows(data, MAX_ROWS)
    if name.endswith((".csv", ".txt")):
        return csv_rows(decode_text(data))
    raise UnsupportedFile("unsupported file type; use CSV or XLSX")


def parse_file(
    filename: str,
    data: bytes,
    *,
    account_key: str,
    account_label: str,
    kind: AccountKind,
    last4: str,
    mapping: dict[str, str] | None = None,
    remembered: Callable[[str], dict[str, str] | None] | None = None,
) -> ParsedStatement:
    """Parse one uploaded file. `remembered` looks up a saved mapping by header signature."""
    rows = read_rows(filename, data)
    if mapping is None and remembered is not None:
        found = (remembered(header_signature(row)) for row in rows[:40])
        mapping = next((m for m in found if m), None)
    result = parse_table(rows, account_key, mapping, is_card=kind == AccountKind.CARD)
    return ParsedStatement(
        account_label=account_label,
        kind=kind,
        last4=last4,
        period=result.period,
        txns=result.txns,
        opening=result.opening,
        closing=result.closing,
        mapping=result.mapping,
        signature=result.signature,
        headers=result.headers,
        skipped_rows=result.skipped_rows,
    )
