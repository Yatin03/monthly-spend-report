from __future__ import annotations

import io
import re
from pathlib import Path

import pytest
from pypdf import PdfReader, PdfWriter
from typer.testing import CliRunner

from monthly_spend_report import cli
from monthly_spend_report.anonymise import anonymise_pdf, pdf_text
from monthly_spend_report.fakepdf import write_pdf
from monthly_spend_report.parsers import MAX_BYTES, UnsupportedFile
from monthly_spend_report.parsers.pdf import Page, PasswordNeeded, Word, lines, read_pages

run = CliRunner()
SECRETS = "RAHUL FICTIONAL LANTERN STREET NOWHERE ZANZIBAR PRIYANKA OKBANK MARKET".split()
NUMBERS = "560001 50100123456789 88123 9876543210 1,23,456.78 1,33,006.78 8,450.75".split()
# (x, text) cells per line, like a statement with columns.
ROWS: list[list[tuple[float, str]]] = [
    [(40, "RAHUL FICTIONAL"), (400, "Statement Date: 05/12/2026")],
    [(40, "14 Lantern Street, Nowhere 560001")],
    [(40, "Account No: 50100123456789"), (400, "15 MARKET ROAD")],
    [(40, "Payment Due Date"), (300, "20 December 2026"), (450, "₹8,450.75")],
    [(40, "Date"), (120, "Narration"), (360, "Withdrawal"), (460, "Balance")],
    [(40, "01/11/2026"), (120, "NEFT-ZANZIBAR-UTR88123"), (360, "1,23,456.78"), (460, "50.00")],
    [(40, "02 Nov 26"), (120, "UPI/PRIYANKA/9876543210@okbank"), (460, "1,33,006.78Cr")],
]


def statement() -> bytes:
    words = []
    for n, row in enumerate(ROWS):
        for x, text in row:
            for part in text.split():
                words.append(Word(part, x, x + 5 * len(part), 40 + 20 * n, 50 + 20 * n))
                x += 5 * len(part) + 5
    return write_pdf([Page(600, 800, words), Page(600, 800, words[:4])])


def locked(password: str) -> bytes:
    writer = PdfWriter(clone_from=PdfReader(io.BytesIO(statement())))
    writer.encrypt(password, algorithm="AES-256")
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def test_words_survive_a_round_trip_in_place() -> None:
    first, second = read_pages(statement())
    assert [w.text for w in lines(first.words)[3]] == [
        *("Payment", "Due", "Date", "20", "December", "2026", "₹8,450.75"),
    ]
    amount = next(w for w in first.words if w.text == "1,23,456.78")
    assert (amount.x0, amount.x1) == pytest.approx((360, 415), abs=0.5)
    assert amount.bottom == pytest.approx(150, abs=0.5)
    assert len(second.words) == 4


@pytest.mark.parametrize("seed", range(20))
def test_anonymised_pdf_leaks_nothing_and_keeps_every_position(seed: int) -> None:
    fake = anonymise_pdf(statement(), seed=seed)
    text = pdf_text(fake)
    for secret in SECRETS + NUMBERS:
        assert secret not in text.upper(), secret
        assert secret.encode() not in fake.upper()
    for before, after in zip(read_pages(statement()), read_pages(fake), strict=True):
        assert [(w.x0, w.x1, w.bottom) for w in after.words] == [
            pytest.approx((w.x0, w.x1, w.bottom), abs=0.5) for w in before.words
        ]
    rows = [" ".join(w.text for w in line) for line in lines(read_pages(fake)[0].words)]
    assert re.fullmatch(r"\S+ \S+ Statement Date: \d\d/\d\d/\d{4}", rows[0])
    assert re.fullmatch(r"Payment Due Date \d\d [A-Z][a-z]+ \d{4} ₹\d,\d{3}\.\d\d", rows[3])
    assert rows[4] == "Date Narration Withdrawal Balance"
    assert re.fullmatch(r"\d\d [A-Z][a-z]{2} \d\d UPI/\S+ \d,\d\d,\d{3}\.\d\dCr", rows[6])


def test_nothing_but_words_reaches_the_new_file() -> None:
    writer = PdfWriter(clone_from=PdfReader(io.BytesIO(statement())))
    writer.add_metadata({"/Author": "RAHUL FICTIONAL"})
    writer.add_attachment("rahul.txt", b"PRIYANKA")
    out = io.BytesIO()
    writer.write(out)
    fake = PdfReader(io.BytesIO(anonymise_pdf(out.getvalue())))
    assert not fake.metadata and not fake.attachments
    assert set(fake.pages[0]["/Resources"]) == {"/Font"}


def test_letters_outside_english_do_not_survive() -> None:
    word = "प्रियंका"
    page = Page(600, 800, [Word(word, 40, 90, 40, 50)])
    assert not set(word) & set(pdf_text(anonymise_pdf(write_pdf([page]))))


def test_locked_damaged_scanned_and_oversized_files() -> None:
    data = locked("open sesame")
    for wrong in ("", "nope"):
        with pytest.raises(PasswordNeeded):
            read_pages(data, wrong)
    assert len(read_pages(data, "open sesame")) == 2
    for bad, message in (
        (b"%PDF-1.7 nonsense", "damaged|pictures"),
        (statement()[:400], "damaged|pictures"),
        (write_pdf([Page(600, 800, [])]), "pictures"),
        (write_pdf([Page(600, 800, [])] * 101), "100 pages"),
        (b"%PDF-" + b"x" * MAX_BYTES, "10 MB"),
    ):
        with pytest.raises(UnsupportedFile, match=message):
            read_pages(bad)


def test_command_asks_again_after_a_wrong_password_and_never_shows_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.chdir(tmp_path)
    source = tmp_path / "rahul.pdf"
    source.write_bytes(locked("open sesame"))
    out = run.invoke(cli.app, ["anonymise", str(source)], input="nope\nopen sesame\nn\n")
    assert "does not open this PDF" in out.output and "Narration" in out.output
    assert list(tmp_path.iterdir()) == [source]
    out = run.invoke(cli.app, ["anonymise", str(source)], input="open sesame\ny\n")
    saved = tmp_path / "statement.anonymised.pdf"
    assert pdf_text(saved.read_bytes()) in out.output  # what was shown is what was saved
    for secret in ("sesame", "nope", "RAHUL FICTIONAL", "PRIYANKA"):
        assert secret not in out.output + caplog.text
    assert not PdfReader(saved).is_encrypted
