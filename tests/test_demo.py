from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pytest

from billdiff import demo, service
from billdiff.core.classify import Kind, classify
from billdiff.store.db import open_db
from billdiff.store.repo import Repo


@pytest.fixture(scope="module")
def repo(tmp_path_factory: pytest.TempPathFactory) -> Repo:
    path = Path(tmp_path_factory.mktemp("demo")) / "demo.db"
    r = Repo(open_db(path, "demo-test-key"))
    demo.load_demo(r)
    return r


def test_demo_has_twelve_complete_months(repo: Repo) -> None:
    for m in range(1, 13):
        assert service.coverage(repo, 2026, m).complete, m


def test_demo_has_two_banks_and_two_cards(repo: Repo) -> None:
    kinds = sorted((a.kind.value, a.last4) for a in repo.accounts())
    assert kinds == [("bank", "1234"), ("bank", "5555"), ("card", "5544"), ("card", "9876")]


def test_bank_statements_reconcile_and_card_csv_is_not_verified(repo: Repo) -> None:
    by_kind = {}
    for s in repo.statements():
        acct = next(a for a in repo.accounts() if a.id == s.account_id)
        by_kind.setdefault(acct.kind.value, []).append(s.reconciliation.verified)
    assert all(by_kind["bank"]) and not any(by_kind["card"])


def test_every_card_payment_is_matched_exactly_once(repo: Repo) -> None:
    transfers = [t for t in repo.ledger() if t.transfer_group]
    groups: dict[str, list[Decimal]] = {}
    for t in transfers:
        assert t.transfer_group is not None
        groups.setdefault(t.transfer_group, []).append(t.amount)
    assert all(len(v) == 2 and sum(v) == 0 for v in groups.values())
    # 11 card payments per card (Feb-Dec) plus 12 own transfers
    assert len(groups) == 11 * 2 + 12


def test_emi_conversion_is_excluded_but_instalments_count(repo: Repo) -> None:
    rows = service.ledger_rows(repo)
    conversion = next(r for r in rows if r.txn.description == "EMI CONVERSION AMAZON 12000")
    first_instalment = next(r for r in rows if r.txn.description == "EMI 1/6 AMAZON")
    assert conversion.txn.txn_date.month == 3 and conversion.kind == Kind.EMI_PRINCIPAL
    assert first_instalment.txn.txn_date.month == 4 and first_instalment.kind == Kind.SPENDING


def test_refund_reduces_spending_in_its_month(repo: Repo) -> None:
    refunds = [r for r in service.ledger_rows(repo) if r.kind == Kind.REFUND]
    assert refunds and all(r.txn.amount > 0 for r in refunds)
    assert all(classify(r.txn, r.account_kind) == Kind.REFUND for r in refunds)


def test_checks_find_the_planted_duplicate_and_large_purchase(repo: Repo) -> None:
    result = service.checks(repo)
    assert len(result["duplicates"]) == 2
    assert any("7812" in str(row["description"]) for row in result["unusual"])


def test_netflix_price_rise_is_recurring(repo: Repo) -> None:
    rec = {r["merchant"]: r for r in service.recurring(repo)}
    assert rec["NETFLIX SUBSCRIPTION"]["price_rise"] is True
    assert rec["NETFLIX SUBSCRIPTION"]["months"] == 12


def test_what_changed_adds_up_for_demo_months(repo: Repo) -> None:
    wf = service.changes(repo, (2026, 10), (2026, 11))
    assert wf is not None
    assert sum((s.delta for s in wf.steps), Decimal("0")) == wf.difference
    for s in wf.steps:
        assert sum(s.merchants.values(), Decimal("0")) == s.delta
