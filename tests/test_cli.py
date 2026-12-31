from __future__ import annotations

import csv
import io
import re
from pathlib import Path

import pytest
from keyring.errors import KeyringLocked
from typer.testing import CliRunner

from monthly_spend_report import cli, ledger
from monthly_spend_report.anonymise import anonymise_file
from monthly_spend_report.parsers import parse_file
from monthly_spend_report.store.db import open_db
from monthly_spend_report.store.repo import Repo

run = CliRunner()
STATEMENT = """Account holder,Rahul Fictional,,,
Address,"14 Lantern Street, Nowhere 560001",,,
Account,50100123456789,,,
Date,Narration,Withdrawal,Deposit,Balance
01/11/2026,NEFT-ZANZIBAR LABS-UTR88123,,"1,23,456.78","1,33,456.78"
02-Nov-26,UPI/PRIYANKA/9876543210@okbank,450.00,,"1,33,006.78"
"""


@pytest.mark.parametrize("seed", range(20))
def test_anonymise_leaks_nothing_and_keeps_the_layout(seed: int) -> None:
    fake = anonymise_file("s.csv", STATEMENT.encode(), seed=seed)
    before = list(csv.reader(io.StringIO(STATEMENT)))
    after = list(csv.reader(io.StringIO(fake)))
    assert [len(r) for r in after] == [len(r) for r in before] and after[3] == before[3]
    outside_header = "\n".join(",".join(r) for n, r in enumerate(after) if n != 3).upper()
    for word in ("RAHUL", "FICTIONAL", "LANTERN", "STREET", "NOWHERE", "ZANZIBAR", "PRIYANKA"):
        assert word not in outside_header
    for number in ("560001", "50100123456789", "88123", "9876543210", "123456", "33,456.78"):
        assert number not in outside_header
    assert re.search(r"\d,\d\d,\d\d\d\.\d\d", after[4][3])  # Indian grouping is layout


def test_anonymised_file_still_parses() -> None:
    fake = anonymise_file("s.csv", STATEMENT.encode(), seed=3)
    parsed = parse_file(
        "s.csv",
        fake.encode(),
        account_key="a",
        account_label="X",
        kind=cli.AccountKind.BANK,
        last4="0000",
    )
    assert len(parsed.txns) == 2


def test_unrecognised_layout_is_fully_replaced() -> None:
    fake = anonymise_file("s.csv", b"Rahul Fictional,Zanzibar\nPriyanka,Lantern\n", seed=1)
    assert not re.search("rahul|fictional|zanzibar|priyanka|lantern", fake, re.I)


def test_anonymise_command_shows_first_and_saves_only_on_yes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    source = tmp_path / "rahul.csv"
    source.write_text(STATEMENT)
    out = run.invoke(cli.app, ["anonymise", str(source)], input="n\n")
    assert "Withdrawal" in out.output and list(tmp_path.iterdir()) == [source]
    run.invoke(cli.app, ["anonymise", str(source)], input="y\n")
    assert (tmp_path / "statement.anonymised.csv").exists()


def test_import_command_reviews_then_saves(
    repo: Repo, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cli, "open_ledger", lambda: repo)
    source = tmp_path / "s.csv"
    source.write_text(STATEMENT)
    out = run.invoke(cli.app, ["import", str(source)], input="y\nn\n")
    assert out.exit_code == 0 and "Verified" in out.output and repo.ledger() == []
    assert "6789" not in out.output and "3210" not in out.output
    answers = "n\nDemo Bank\nbank\n2026-11-01:2026-11-30\ny\n"
    run.invoke(cli.app, ["import", str(source)], input=answers)
    assert len(repo.ledger()) == 2 and repo.accounts()[0].label == "Demo Bank"
    assert repo.statements()[0].period.end.day == 30


def test_browser_never_opens_an_address_it_may_have_saved(monkeypatch: pytest.MonkeyPatch) -> None:
    """Another local app on the same address once showed up instead of Monthly Spend Report."""
    opened: list[str] = []

    class Now:
        def __init__(self, _: float, call: object, args: list[str]) -> None:
            opened.extend(args)

        def start(self) -> None: ...

    monkeypatch.setattr(cli.threading, "Timer", Now)
    monkeypatch.setattr(cli.uvicorn, "run", lambda *_, **__: None)
    for _ in range(2):
        assert run.invoke(cli.app, ["--demo"]).exit_code == 0
    assert len(set(opened)) == 2 and all("/?" in url for url in opened)
    assert not any(":8765" in url for url in opened)


@pytest.mark.parametrize("problem", ["wrong key", "keychain refused"])
def test_ledger_problems_are_explained_not_crashed(
    problem: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(ledger, "DATA_DIR", tmp_path)
    if problem == "wrong key":
        open_db(tmp_path / "ledger.db", "another key").close()
        monkeypatch.setattr(ledger, "get_or_create_key", lambda: "this key")
    else:

        def refuse() -> str:
            raise KeyringLocked("no")

        monkeypatch.setattr(ledger, "get_or_create_key", refuse)
    out = run.invoke(cli.app, ["--no-browser"])
    assert out.exit_code == 1 and "Keychain" in out.output and "Traceback" not in out.output
