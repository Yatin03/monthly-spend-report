"""Find the transaction table in a text PDF and turn it into rows, whatever the bank.

A PDF has no cells, only words at positions. The header line gives the columns. A transaction
starts on a line that begins with a date, amounts go to the nearest money column, and what is
left over is the description. The balance and due checks then show whether a row was missed.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from datetime import datetime, timedelta

from monthly_spend_report.core.dates import DateError, parse_date
from monthly_spend_report.core.types import Period
from monthly_spend_report.parsers.identify import billing_period
from monthly_spend_report.parsers.pdf import Page, Word, lines
from monthly_spend_report.parsers.table import TableError, auto_mapping

MONEY = ("debit", "credit", "amount", "balance")
SPACE = 1.1  # a gap wider than this many characters starts a new column
MAX_LAYOUTS = 12
_TIME = re.compile(r"\|?\d{1,2}:\d{2}(?::\d{2})?|[AP]M|HRS|\|", re.IGNORECASE)
_AMOUNT = re.compile(
    r"[-+(]?(?:(?:₹|Rs\.?)?[-+]?\d[\d,]*\.\d{1,2}|(?:₹|Rs\.?)[-+]?\d[\d,]*)\)?"
    r"(?:\(?(?:Cr|Dr)\)?)?\.?",
    re.IGNORECASE,
)
_WHOLE = re.compile(r"\d{1,3}(?:,\d{2,3})*")
_MARK = re.compile(r"\(?[CD]r?\)?\.?", re.IGNORECASE)  # Cr or Dr printed after the amount
_CURRENCY = re.compile(r"₹|Rs\.?|INR|`|-", re.IGNORECASE)
_NO_YEAR = ("%d %b", "%d %B", "%b %d", "%B %d", "%d-%b", "%d/%m")
LATE = timedelta(days=45)  # how long before the period a purchase can be and still be billed


@dataclass(frozen=True, slots=True)
class Column:
    name: str
    x0: float
    x1: float
    role: str = ""


def pdf_table(pages: list[Page], filename: str = "") -> tuple[list[list[str]], list[list[str]]]:
    """(the header and its rows, every other line). Raises TableError when no table is found."""
    printed = [lines(page.words) for page in pages]
    around = [[w.text for w in line] for page in printed for line in page]
    if period := billing_period([*around, [filename.replace("_", " ")]]):
        printed = [[_with_year(line, period) for line in page] for page in printed]
    best: tuple[int, list[list[str]], list[list[str]]] = (0, [], [])
    for header in _headers(printed):
        rows, rest = _read(printed, header)
        if len(rows) > best[0]:
            best = (len(rows), [[c.name for c in header], *rows], rest)
    if not best[0] and (unnamed := _unnamed(printed)):
        rows, rest = _read(printed, unnamed)
        best = (len(rows), [[c.name for c in unnamed], *rows], rest)
    if not best[0]:
        raise TableError("no table of transactions was found in this PDF")
    return best[1], best[2]


def cells(line: list[Word]) -> list[Column]:
    """Words of one printed line joined into cells wherever the gap is only a space."""
    return _columns([line])


def _columns(group: list[list[Word]]) -> list[Column]:
    words = [w for line in group for w in line]
    width = sum(w.x1 - w.x0 for w in words) / max(sum(len(w.text) for w in words), 1)
    blocks: list[tuple[float, float, list[Word]]] = []
    for w in sorted(words, key=lambda w: w.x0):
        if blocks and w.x0 - blocks[-1][1] <= SPACE * width:
            x0, x1, inside = blocks[-1]
            blocks[-1] = (x0, max(x1, w.x1), [*inside, w])
        else:
            blocks.append((w.x0, w.x1, [w]))
    out = []
    for x0, x1, inside in blocks:
        text = " ".join(w.text for line in lines(inside) for w in line)
        out.append(Column(text, x0, x1))
    return out


def _with_roles(columns: list[Column]) -> list[Column] | None:
    names = [c.name for c in columns]
    mapping = auto_mapping(names)
    if not {"date", "description"} <= set(mapping) or not {"amount", "debit", "credit"} & set(
        mapping
    ):
        return None
    roles = {names.index(name): role for role, name in mapping.items()}
    return [Column(c.name, c.x0, c.x1, roles.get(n, "")) for n, c in enumerate(columns)]


def _headers(printed: list[list[list[Word]]]) -> list[list[Column]]:
    """Every different line, or two or three lines together, that names the needed columns."""
    found: dict[tuple[str, ...], list[Column]] = {}
    for page in printed:
        for i in range(len(page)):
            for tall in (1, 2, 3):
                group = page[i : i + tall]
                if len(group) < tall or sum(len(line) for line in group) > 40:
                    continue
                columns = _with_roles(_columns(group))
                if columns and len(columns) >= 3:
                    found.setdefault(tuple(c.name for c in columns), columns)
        if len(found) >= MAX_LAYOUTS:
            break
    # More recognised columns first; between equals, the plainer header.
    ranked = sorted(found.values(), key=lambda h: (-sum(bool(c.role) for c in h), len(h)))
    return ranked[:MAX_LAYOUTS]


def _unnamed(printed: list[list[list[Word]]]) -> list[Column] | None:
    """Columns worked out from the rows, for a table whose headings are missing or not known.

    Only when rows hold one amount each: with two, nothing says which is the payment.
    """
    dates, seconds, texts, amounts = [], [], [], []
    unclear = 0
    for line in (line for page in printed for line in page):
        used = _leading_date(line)[1]
        rest = line[used:]
        found = [w for w in rest if _AMOUNT.fullmatch(w.text)]
        text = [w for w in rest if sum(ch.isalpha() for ch in w.text) > 2 and w not in found]
        if not used or not found or not text or text[0].x0 > found[-1].x0:
            continue
        unclear += len(found) > 1
        dates += line[:used]
        seconds += [w for w in rest if w.x1 < text[0].x0 and _is_date(w.text)]
        texts.append(text[0])
        amounts.append(found[-1])
    if len(amounts) < 2 or unclear * 2 > len(amounts):
        return None

    def column(name: str, words: list[Word], role: str) -> Column:
        return Column(name, min(w.x0 for w in words), max(w.x1 for w in words), role)

    out = [column("Date", dates, "date")]
    if seconds:
        out.append(column("Posted", seconds, ""))
    amount = column("Amount", amounts, "amount")
    start = min(w.x0 for w in texts)
    return [*out, Column("Description", start, max(start, amount.x0 - 1), "description"), amount]


def _with_year(line: list[Word], period: Period) -> list[Word]:
    """A line that starts with a day and month, with the year this statement gives them."""
    if _leading_date(line)[1]:
        return line
    for size in (2, 1):
        text = " ".join(w.text for w in line[:size])
        for form in _NO_YEAR:
            for year in {period.start.year, period.end.year}:
                try:
                    day = datetime.strptime(f"{year} {text}", f"%Y {form}").date()
                except ValueError:
                    continue
                if period.start - LATE <= day <= period.end:
                    whole = replace(line[0], text=day.isoformat(), x1=line[:size][-1].x1)
                    return [whole, *line[size:]]
    return line


def _read(
    printed: list[list[list[Word]]], header: list[Column]
) -> tuple[list[list[str]], list[list[str]]]:
    rows: list[list[str]] = []
    rest: list[list[str]] = []
    names = {w for c in header for w in c.name.split()}
    description = next(n for n, c in enumerate(header) if c.role == "description")
    for page in printed:
        starts: list[tuple[float, float, list[str]]] = []
        pending: list[tuple[float, float, str]] = []  # wrapped description lines
        repeats = [i for i, line in enumerate(page) if len(line) > 1 and _is_header(line, names)]
        first = min(repeats, default=-1)
        for i, line in enumerate(page):
            top, bottom = min(w.top for w in line), max(w.bottom for w in line)
            if i in repeats or i < first:
                if i < first:
                    rest.append([c.name for c in cells(line)])
                continue
            row = _row(line, header, description)
            if row:
                starts.append((top, bottom, row))
                rows.append(row)
            elif (text := _wrapped(line, header, description)) is not None:
                pending.append((top, bottom, text))
            else:
                rest.append([c.name for c in cells(line)])
        _join(starts, pending, description)
    return rows, rest


def _is_header(line: list[Word], names: set[str]) -> bool:
    return all(w.text in names for w in line)


def _row(line: list[Word], header: list[Column], description: int) -> list[str] | None:
    """The line as cells, or None unless it starts with a date and holds an amount."""
    start, used = _leading_date(line)
    if not used:
        return None
    out = [""] * len(header)
    out[next(n for n, c in enumerate(header) if c.role == "date")] = start
    paid_in = False
    last = -1  # the money column filled last, for a Cr or Dr printed after it
    for w in line[used:]:
        n = _nearest(w, header)
        money = header[n].role in MONEY
        whole = _WHOLE.fullmatch(w.text) and _under(w, header[n])
        if money and (_AMOUNT.fullmatch(w.text) or whole):
            text = w.text.rstrip(".")
            if header[n].role == "amount" and (text.startswith("+") or paid_in):
                text = f"{text.lstrip('+')} Cr"
            out[n], last, paid_in = _joined(out[n], text), n, False
        elif last >= 0 and _MARK.fullmatch(w.text) and header[n].role != "drcr":
            if not out[last].endswith("Cr"):
                out[last] += " Cr" if w.text.lstrip("(")[0] in "Cc" else " Dr"
            last = -1
        elif money and w.text == "+":
            paid_in = True
        elif money and _CURRENCY.fullmatch(w.text):
            continue
        elif out[description] == "" and _TIME.fullmatch(w.text):
            continue
        elif n != description and not money and _under(w, header[n]) and header[n].role != "date":
            out[n] = _joined(out[n], w.text)
        elif header[n].role in ("date", "") and _is_date(w.text):
            continue  # a second date, such as the value date
        else:
            out[description] = _joined(out[description], w.text)
    has_amount = any(out[n] for n, c in enumerate(header) if c.role in MONEY)
    return out if has_amount else None


def _joined(a: str, b: str) -> str:
    return f"{a} {b}".strip()


def _leading_date(line: list[Word]) -> tuple[str, int]:
    """The date a line starts with and how many words it took, after any serial number."""
    for skip in (0, 1):
        if skip and not re.fullmatch(r"\d{1,5}\.?", line[0].text):
            break
        for size in (3, 1):
            text = " ".join(w.text for w in line[skip : skip + size]).rstrip("|,")
            if _is_date(text):
                return text, skip + min(size, len(line) - skip)
    return "", 0


def _is_date(text: str) -> bool:
    try:
        parse_date(text)
    except DateError:
        return False
    return True


def _nearest(w: Word, header: list[Column]) -> int:
    def distance(c: Column) -> tuple[float, float]:
        apart = max(c.x0 - w.x1, w.x0 - c.x1, 0.0)
        middle = abs((c.x0 + c.x1) - (w.x0 + w.x1)) / 2
        return apart, min(abs(c.x1 - w.x1), abs(c.x0 - w.x0), middle)

    return min(range(len(header)), key=lambda n: distance(header[n]))


def _under(w: Word, c: Column) -> bool:
    return w.x0 < c.x1 and w.x1 > c.x0


def _wrapped(line: list[Word], header: list[Column], description: int) -> str | None:
    """The text of a line that only continues a description, or None for anything else."""
    column = header[description]
    dates = [c for c in header if c.role == "date"]
    left = max((c.x0 for c in dates if c.x0 < column.x0), default=0.0)
    right = min((c.x0 for c in header if c.role in MONEY and c.x0 > column.x0), default=1e9)
    if line[0].x0 <= left + 2 or line[-1].x1 > right or _leading_date(line)[1]:
        return None
    inside = [w for w in line if header[_nearest(w, header)].role in ("", "description")]
    return " ".join(w.text for w in line) if len(inside) == len(line) else None


def _join(
    starts: list[tuple[float, float, list[str]]],
    pending: list[tuple[float, float, str]],
    description: int,
) -> None:
    """Give each wrapped line to its transaction.

    Most banks print the date on the first line of a transaction. Some centre it, which shows
    as wrapped text above the first date; then the nearest date owns the line.
    """
    if not starts:
        return
    centred = bool(pending) and pending[0][0] < starts[0][0]
    parts: dict[int, list[tuple[float, str]]] = {}
    ends = {n: bottom for n, (_, bottom, _) in enumerate(starts)}
    for top, bottom, text in pending:
        before = [n for n, s in enumerate(starts) if s[0] <= top]
        if centred:
            owner = min(range(len(starts)), key=lambda n: abs(starts[n][0] - top))
        elif before:
            owner = before[-1]
        else:
            continue
        if not centred and top - ends[owner] > 1.5 * (bottom - top):
            continue  # a paragraph below the table, not part of the last row
        ends[owner] = bottom
        parts.setdefault(owner, []).append((top, text))
    for owner, found in parts.items():
        top, _, row = starts[owner]
        row[description] = " ".join(
            text for _, text in sorted([*found, (top, row[description])]) if text
        )
