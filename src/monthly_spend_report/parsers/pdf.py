"""Read the words of a text-based PDF with their positions. Bank parsers build on this."""

from __future__ import annotations

import io
import logging
from collections.abc import Iterable
from dataclasses import dataclass

import pdfplumber
from pdfminer.pdfdocument import PDFPasswordIncorrect

from monthly_spend_report.parsers import MAX_BYTES, UnsupportedFile

MAX_PAGES = 100
MAX_WORDS = 200_000
LINE_TOLERANCE = 3  # points; words this close vertically are on one line

# pdfminer can put pieces of the document in its messages.
logging.getLogger("pdfminer").setLevel(logging.CRITICAL)


class PasswordNeeded(ValueError):
    """The PDF is locked, and the password given (if any) does not open it."""


@dataclass(frozen=True, slots=True)
class Word:
    text: str
    x0: float
    x1: float
    top: float
    bottom: float


@dataclass(frozen=True, slots=True)
class Page:
    width: float
    height: float
    words: list[Word]


def read_pages(data: bytes, password: str = "") -> list[Page]:
    """The password is used here once and is never stored or logged."""
    # ponytail: size, page and word limits only; a hostile file can still unpack to a lot of
    # memory. Move this to a child process with a limit if files ever come from other people.
    if len(data) > MAX_BYTES:
        raise UnsupportedFile("file is larger than 10 MB")
    pages: list[Page] = []
    try:
        with pdfplumber.open(io.BytesIO(data), password=password) as pdf:
            if len(pdf.pages) > MAX_PAGES:
                raise UnsupportedFile(f"more than {MAX_PAGES} pages")
            for page in pdf.pages:
                upright = page.filter(lambda o: o.get("upright", True)).dedupe_chars()
                words = [
                    Word(w["text"], w["x0"], w["x1"], w["top"], w["bottom"])
                    for w in upright.extract_words(x_tolerance_ratio=0.2)
                ]
                pages.append(Page(float(page.width), float(page.height), words))
                page.close()
                if sum(len(p.words) for p in pages) > MAX_WORDS:
                    raise UnsupportedFile("too much text for a statement")
    except UnsupportedFile:
        raise
    except Exception as exc:  # pdfminer raises many types on damaged files
        if any(isinstance(e, PDFPasswordIncorrect) for e in (exc, *exc.args, exc.__cause__)):
            raise PasswordNeeded("the PDF needs its password") from None
        raise UnsupportedFile("the PDF is damaged") from None
    texts = [w.text for p in pages for w in p.words]
    if not texts:
        raise UnsupportedFile("the PDF holds pictures, not text; scanned statements do not work")
    if sum("(cid:" in t for t in texts) * 5 > len(texts):
        raise UnsupportedFile("the PDF hides its text behind an unreadable font")
    return pages


def lines(words: Iterable[Word]) -> list[list[Word]]:
    """Words grouped into lines, top to bottom and left to right."""
    out: list[list[Word]] = []
    for word in sorted(words, key=lambda w: (w.bottom, w.x0)):
        if out and word.bottom - out[-1][0].bottom <= LINE_TOLERANCE:
            out[-1].append(word)
        else:
            out.append([word])
    return [sorted(line, key=lambda w: w.x0) for line in out]
