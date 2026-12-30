"""Turn an uploaded file into a ParsedStatement. Files are untrusted: limits, no code run."""

from __future__ import annotations

import csv
import io

from billdiff.core.types import AccountKind, ParsedStatement
from billdiff.parsers.table import excel_rows, parse_table

MAX_BYTES = 10 * 1024 * 1024
MAX_ROWS = 100_000


class UnsupportedFile(ValueError):
    """Not a file type or layout BillDiff can read yet."""


def _decode(data: bytes) -> str:
    if b"\x00" in data[:4096]:
        raise UnsupportedFile("this looks like a binary file, not CSV text")
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise UnsupportedFile("text encoding not recognised")


def _csv_rows(text: str) -> list[list[str]]:
    sample = text[:4096]
    delimiter = ","
    counts = {d: sample.count(d) for d in (",", ";", "\t", "|")}
    best = max(counts, key=lambda d: counts[d])
    if counts[best] > 0:
        delimiter = best
    rows = list(csv.reader(io.StringIO(text), delimiter=delimiter))
    if len(rows) > MAX_ROWS:
        raise UnsupportedFile(f"more than {MAX_ROWS} rows")
    return rows


def parse_file(
    filename: str,
    data: bytes,
    *,
    account_key: str,
    account_label: str,
    kind: AccountKind,
    last4: str,
    mapping: dict[str, str] | None = None,
) -> ParsedStatement:
    """Parse one uploaded file into a ParsedStatement. Raises UnsupportedFile or TableError."""
    if len(data) > MAX_BYTES:
        raise UnsupportedFile("file is larger than 10 MB")
    name = filename.lower()
    if data[:4] == b"%PDF":
        raise UnsupportedFile("PDF statements are added bank by bank, after the CSV and Excel step")
    if name.endswith(".xlsx"):
        rows = excel_rows(data)
    elif name.endswith((".csv", ".txt")):
        rows = _csv_rows(_decode(data))
    else:
        raise UnsupportedFile(f"unsupported file type: {filename}")

    result = parse_table(rows, account=account_key, mapping=mapping)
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
    )
