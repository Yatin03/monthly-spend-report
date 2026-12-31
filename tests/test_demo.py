from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pytest

from monthly_spend_report import demo, service
from monthly_spend_report.core.classify import Kind
from monthly_spend_report.store.db import open_db
from monthly_spend_report.store.repo import Repo


@pytest.fixture(scope="module")
def repo(tmp_path_factory: pytest.TempPathFactory) -> Repo:
    r = Repo(open_db(tmp_path_factory.mktemp("demo") / Path("demo.db"), "demo-key"))
    assert demo.load_demo(r) == 48
    return r


def test_twelve_complete_months_two_banks_two_cards(repo: Repo) -> None:
    assert len(service.months(repo)) == 12
    assert all(service.coverage(repo, 2026, m).complete for m in range(1, 13))
    assert sorted(a.kind.value for a in repo.accounts()) == ["bank", "bank", "card", "card"]


def test_every_card_payment_and_own_transfer_is_matched(repo: Repo) -> None:
    groups: dict[str, list[Decimal]] = {}
    for t in repo.ledger():
        if t.transfer_group:
            groups.setdefault(t.transfer_group, []).append(t.amount)
    assert len(groups) == 11 * 2 + 12
    assert all(len(v) == 2 and sum(v) == 0 for v in groups.values())
    assert service.checks(repo)["unmatched_card_payments"] == []


def test_only_the_planted_statement_does_not_reconcile(repo: Repo) -> None:
    [bad] = service.unverified(repo)
    assert bad["gap"] == "50.00" and bad["account"] == "Demo Card B"


def test_emi_counts_instalments_only(repo: Repo) -> None:
    kinds = {r.txn.description: r.kind for r in service.ledger_rows(repo)}
    assert kinds["EMI CONVERSION AMAZON 12000"] == Kind.EMI_PRINCIPAL
    assert kinds["EMI 1/6 AMAZON"] == Kind.SPENDING


def test_checks_have_something_to_show(repo: Repo) -> None:
    found = service.checks(repo)
    names = {k: {r.merchant for r in v} for k, v in found.items()}
    assert "UBER TRIP" in names["duplicates"] and "BLUE TOKAI" in names["duplicates"]
    assert names["unusual"] == {"AMAZON MARKETPLACE"}
    assert names["new_merchants"] == {"NORTHWIND PHARMACY"}
    assert names["uncategorised"] == {"LANTERN VENTURES"}


def test_recurring_shows_subscription_rise_emi_and_rent(repo: Repo) -> None:
    found = {s.merchant: s for s in service.recurring(repo)}
    netflix = found["NETFLIX SUBSCRIPTION"]
    assert (netflix.first, netflix.latest) == (Decimal("649.00"), Decimal("699.00"))
    assert {"EMI AMAZON", "RENT DEMO", "SPOTIFY PREMIUM"} <= set(found)


def test_waterfall_ends_match_the_overview(repo: Repo) -> None:
    for m in range(2, 13):
        wf = service.changes(repo, (2026, m - 1), (2026, m))
        assert wf is not None
        assert wf.cur_total == service.month_summary(repo, 2026, m).spending
        assert sum((s.delta for s in wf.steps), Decimal(0)) == wf.difference
