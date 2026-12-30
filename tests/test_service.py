from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pytest

from billdiff import service
from billdiff.core.types import AccountKind
from billdiff.store.db import open_db
from billdiff.store.repo import Repo

FIX = Path(__file__).parent / "fixtures"
D = Decimal


@pytest.fixture
def repo(tmp_path: Path) -> Repo:
    return Repo(open_db(tmp_path / "t.db", "test-key-not-secret"))


def bank_bytes() -> bytes:
    return (FIX / "demo_bank_a.csv").read_bytes()


def card_bytes() -> bytes:
    return (FIX / "demo_card_a.csv").read_bytes()


def do_import(repo: Repo, name: str, data: bytes, label: str, kind: AccountKind, last4: str):  # type: ignore[no-untyped-def]
    review = service.review_import(
        repo, filename=name, data=data, account_label=label, account_kind=kind, last4=last4
    )
    service.save_review(repo, review)
    return review


def test_bank_import_is_verified_and_stored_encrypted(repo: Repo) -> None:
    review = do_import(repo, "bank.csv", bank_bytes(), "Demo Bank A", AccountKind.BANK, "1234")
    assert review.reconciliation.verified
    assert len(repo.ledger()) == 4


def test_card_payment_is_linked_as_transfer_across_accounts(repo: Repo) -> None:
    do_import(repo, "bank.csv", bank_bytes(), "Demo Bank A", AccountKind.BANK, "1234")
    card_payment = (
        b"Transaction Date,Description,Amount,Dr/Cr\n"
        b"05-11-2026,PAYMENT RECEIVED - THANK YOU,21450.00,Cr\n"
    )
    review = service.review_import(
        repo,
        filename="card.csv",
        data=card_payment,
        account_label="Demo Card",
        account_kind=AccountKind.CARD,
        last4="9876",
    )
    assert len(review.transfer_pairs) == 1
    service.save_review(repo, review)
    groups = [
        t.transfer_group for t in repo.ledger() if t.amount in (D("-21450.00"), D("21450.00"))
    ]
    assert len(groups) == 2 and groups[0] is not None and groups[0] == groups[1]


def test_reimporting_same_file_is_refused(repo: Repo) -> None:
    do_import(repo, "bank.csv", bank_bytes(), "Demo Bank A", AccountKind.BANK, "1234")
    again = service.review_import(
        repo,
        filename="bank.csv",
        data=bank_bytes(),
        account_label="Demo Bank A",
        account_kind=AccountKind.BANK,
        last4="1234",
    )
    assert again.already_imported
    assert service.save_review(repo, again) is None
    assert len(repo.ledger()) == 4


def test_overlapping_statement_adds_only_new_rows(repo: Repo) -> None:
    first = (
        b"Date,Narration,Withdrawal Amt.,Deposit Amt.,Closing Balance\n"
        b"02/11/2026,COFFEE HOUSE,450.00,,9550.00\n"
        b"03/11/2026,FLIPKART,1200.00,,8350.00\n"
        b"04/11/2026,NETFLIX,649.00,,7701.00\n"
    )
    second = (
        b"Date,Narration,Withdrawal Amt.,Deposit Amt.,Closing Balance\n"
        b"03/11/2026,FLIPKART,1200.00,,8350.00\n"
        b"04/11/2026,NETFLIX,649.00,,7701.00\n"
        b"05/11/2026,ZOMATO,300.00,,7401.00\n"
    )
    do_import(repo, "a.csv", first, "Demo Bank A", AccountKind.BANK, "1234")
    review = service.review_import(
        repo,
        filename="b.csv",
        data=second,
        account_label="Demo Bank A",
        account_kind=AccountKind.BANK,
        last4="1234",
    )
    assert review.duplicate_rows == 2
    assert [t.description for t in review.new_rows] == ["ZOMATO"]


def test_identical_purchases_in_one_statement_both_survive(repo: Repo) -> None:
    data = (
        b"Date,Narration,Withdrawal Amt.,Deposit Amt.,Closing Balance\n"
        b"12/11/2026,BLUE TOKAI COFFEE,450.00,,9100.00\n"
        b"12/11/2026,BLUE TOKAI COFFEE,450.00,,8650.00\n"
    )
    do_import(repo, "a.csv", data, "Demo Bank A", AccountKind.BANK, "1234")
    assert len(repo.ledger()) == 2


def test_partial_month_refuses_waterfall_and_names_missing_account(repo: Repo) -> None:
    do_import(repo, "bank.csv", bank_bytes(), "Demo Bank A", AccountKind.BANK, "1234")
    do_import(repo, "card.csv", card_bytes(), "Demo Card", AccountKind.CARD, "9876")
    cov = service.coverage(repo, 2026, 11)
    assert not cov.complete
    assert set(cov.missing_accounts) == {"Demo Bank A", "Demo Card"}  # neither covers all of Nov
    assert service.changes(repo, (2026, 10), (2026, 11)) is None


def test_column_mapping_is_remembered_for_next_time(repo: Repo) -> None:
    unknown = b"When,What,Money\n04/11/2026,SHOP,-150.00\n"
    mapping = {"date": "When", "description": "What", "amount": "Money"}
    review = service.review_import(
        repo,
        filename="x.csv",
        data=unknown,
        account_label="X",
        account_kind=AccountKind.CARD,
        last4="5555",
        mapping=mapping,
    )
    service.save_review(repo, review)
    assert repo.get_mapping(review.parsed.signature) == mapping


def test_user_rule_applies_to_new_rows(repo: Repo) -> None:
    repo.add_rule("SHOP", "Shopping")
    review = service.review_import(
        repo,
        filename="x.csv",
        data=b"Date,Narration,Amount\n04/11/2026,SHOP 9,-150.00\n",
        account_label="X",
        account_kind=AccountKind.CARD,
        last4="5555",
    )
    service.save_review(repo, review)
    assert repo.ledger()[0].category == "Shopping"


def test_recategorise_with_similar_rows(repo: Repo) -> None:
    data = (
        b"Date,Narration,Amount\n"
        b"04/11/2026,XYZ TRADING 1,-100.00\n"
        b"05/11/2026,XYZ TRADING 2,-200.00\n"
    )
    review = service.review_import(
        repo,
        filename="x.csv",
        data=data,
        account_label="X",
        account_kind=AccountKind.CARD,
        last4="5555",
    )
    service.save_review(repo, review)
    first = repo.ledger()[0]
    assert first.id is not None
    assert service.similar_count(repo, first.id, "Shopping") == 1
    service.apply_category(repo, first.id, "Shopping", pattern="XYZ TRADING", similar=True)
    assert {t.category for t in repo.ledger()} == {"Shopping"}


def test_wrong_key_cannot_read_the_ledger(tmp_path: Path) -> None:
    path = tmp_path / "t.db"
    repo = Repo(open_db(path, "right"))
    repo.ensure_account("A", AccountKind.BANK, "1111")
    with pytest.raises(Exception, match="does not match"):
        open_db(path, "wrong")
