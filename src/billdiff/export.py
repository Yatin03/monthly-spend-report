"""CSV export with formula-injection protection.

Text that a spreadsheet would read as a formula (=, +, -, @, tab, CR) gets a leading
apostrophe. Amounts are written as plain numbers and never prefixed, because a minus sign
is meaningful there.
"""

from __future__ import annotations

import csv
import io
from collections.abc import Iterable

_DANGEROUS = ("=", "+", "-", "@", "\t", "\r")


def neutralise(text: str) -> str:
    return "'" + text if text.startswith(_DANGEROUS) else text


def transactions_csv(rows: Iterable[dict[str, object]]) -> str:
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(["date", "account", "description", "amount", "category", "note"])
    for r in rows:
        writer.writerow(
            [
                neutralise(str(r["date"])),
                neutralise(str(r["account"])),
                neutralise(str(r["description"])),
                str(r["amount"]),
                neutralise(str(r["category"])),
                neutralise(str(r.get("note", ""))),
            ]
        )
    return buf.getvalue()
