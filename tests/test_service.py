from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from conftest import Import

from monthly_spend_report import service
from monthly_spend_report.core.categorise import PEOPLE
from monthly_spend_report.core.types import AccountKind, Period
from monthly_spend_report.store.db import WrongKeyError, open_db
from monthly_spend_report.store.repo import Repo

D = Decimal
FIX = Path(__file__).parent / "fixtures"
HEAD = "Date,Narration,Withdrawal,Deposit,Balance\n"
CARD = "Date,Description,Amount,Dr/Cr\n"
NOV = Period(date(2026, 11, 1), date(2026, 11, 30))
SHOPS = (
    "Date,Narration,Amount\n04/11/2026,XYZ TRADING 1,-100.00\n05/11/2026,XYZ TRADING 2,-200.00\n"
)


def test_nothing_is_saved_until_the_review_is_accepted(repo: Repo, review: Import) -> None:
    r = review((FIX / "demo_bank_a.csv").read_text())
    assert r.reconciliation.verified and repo.ledger() == [] and repo.accounts() == []
    service.save_review(repo, r)
    assert len(repo.ledger()) == 4


@pytest.mark.parametrize("card_first", [True, False])
def test_card_payment_links_in_either_import_order(
    repo: Repo, review: Import, card_first: bool
) -> None:
    files = [
        ((FIX / "demo_bank_a.csv").read_text(), "bank", "1234"),
        (CARD + "05/11/2026,PAYMENT RECEIVED,21450.00,Cr\n", "card", "9876"),
    ]
    for text, kind, last4 in reversed(files) if card_first else files:
        service.save_review(repo, review(text, kind, last4))
    linked = [t for t in repo.ledger() if t.transfer_group]
    assert sorted(t.amount for t in linked) == [D("-21450.00"), D("21450.00")]
    assert service.month_summary(repo, 2026, 11).spending == D("649.00") + D("2000.00")


def test_overlapping_files_reviewed_together_do_not_duplicate(repo: Repo, review: Import) -> None:
    a = review(HEAD + "02/11/2026,COFFEE,450,,9550\n03/11/2026,FLIPKART,1200,,8350\n")
    b = review(HEAD + "03/11/2026,FLIPKART,1200,,8350\n04/11/2026,NETFLIX,649,,7701\n")
    service.save_review(repo, a)
    service.save_review(repo, b)
    assert [t.description for t in repo.ledger()] == ["COFFEE", "FLIPKART", "NETFLIX"]


def test_same_file_twice_in_one_batch_is_saved_once(repo: Repo, review: Import) -> None:
    text = HEAD + "02/11/2026,COFFEE,450,,9550\n02/11/2026,COFFEE,450,,9100\n"
    first, second = review(text), review(text)
    assert service.save_review(repo, first) is not None
    assert service.save_review(repo, second) is None
    assert len(repo.ledger()) == 2  # two identical genuine coffees survive


def test_failed_save_leaves_nothing_behind(
    repo: Repo, review: Import, monkeypatch: pytest.MonkeyPatch
) -> None:
    r = review(SHOPS)
    monkeypatch.setattr(repo, "save_mapping", lambda *_: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        service.save_review(repo, r)
    assert repo.ledger() == [] and repo.statements() == [] and repo.accounts() == []


def test_partial_month_is_not_compared(repo: Repo, review: Import) -> None:
    service.save_review(repo, review(SHOPS))
    assert service.coverage(repo, 2026, 11).missing_accounts == ("Demo",)
    assert service.changes(repo, (2026, 10), (2026, 11)) is None


def test_stated_period_completes_a_month(repo: Repo, review: Import) -> None:
    service.save_review(repo, review(SHOPS, period=NOV))
    assert service.coverage(repo, 2026, 11).complete


def test_overlapping_statements_each_keep_their_shared_rows(repo: Repo, review: Import) -> None:
    head = "Date,Narration,Amount\n"
    shared = "15/11/2026,ACME STORE,-40.00\n"
    for text in (
        f"{head}01/11/2026,ACME STORE,-10.00\n{shared}",
        f"{head}{shared}20/11/2026,ACME STORE,-5.00\n",
    ):
        service.save_review(repo, review(text))
    first, second = repo.statements()
    wf = service.statement_changes(repo, first.id, second.id)
    assert (wf.prev_total, wf.cur_total) == (D("50.00"), D("45.00"))


def test_card_totals_reconcile_and_show_the_gap_and_due(repo: Repo, review: Import) -> None:
    text = CARD + (
        "02/11/2026,SHOP,8450.75,Dr\n03/11/2026,INTEREST CHARGED,236.00,Dr\n"
        "05/11/2026,PAYMENT RECEIVED,12000.00,Cr\n06/11/2026,SHOP REFUND,500.00,Cr\n"
    )
    due = date(2026, 12, 20)
    good = review(text, "card", totals=service.CardTotals(D("12000"), D("8186.75"), due))
    bad = review(text, "card", totals=service.CardTotals(D("12000"), D("8236.75"), due))
    assert good.reconciliation.verified
    assert not bad.reconciliation.verified and bad.reconciliation.gap == D("50.00")
    service.save_review(repo, bad)
    [card] = service.card_dues(repo)
    assert (card.remaining, card.due_date, card.gap) == (D("8236.75"), due, D("50.00"))


def test_remembered_mapping_is_used_for_headers_nothing_recognises(
    repo: Repo, review: Import
) -> None:
    text = "When,What,Money\n04/11/2026,SHOP,-150.00\n"
    columns = {"date": "When", "description": "What", "amount": "Money"}
    service.save_review(repo, review(text, mapping=columns))
    again = review("When,What,Money\n09/12/2026,SHOP,-70.00\n")
    assert [t.amount for t in again.new_rows] == [D("-70.00")]


def test_correcting_similar_rows_also_teaches_future_imports(repo: Repo, review: Import) -> None:
    service.save_review(repo, review(SHOPS))
    first = service.ledger_rows(repo)[0].id
    assert len(service.similar_rows(repo, first, "Shopping")) == 1
    assert service.set_category(repo, first, "Shopping", similar=True) == 2
    service.save_review(repo, review("Date,Narration,Amount\n09/12/2026,XYZ TRADING 9,-5.00\n"))
    assert {t.category for t in repo.ledger()} == {"Shopping"}


def test_split_moves_spending_and_must_add_up(repo: Repo, review: Import) -> None:
    service.save_review(repo, review(SHOPS))
    first = service.ledger_rows(repo)[0].id
    with pytest.raises(ValueError, match="exactly 100.00"):
        service.split(repo, first, [("Gifts", D("60.00")), ("Dining", D("39.99"))])
    service.split(repo, first, [("Gifts", D("60.00")), (PEOPLE, D("40.00"))])
    s = service.month_summary(repo, 2026, 11)
    assert (s.spending, s.people) == (D("260.00"), D("40.00"))


def test_delete_all_empties_everything(repo: Repo, review: Import) -> None:
    service.save_review(repo, review(SHOPS))
    service.split(repo, service.ledger_rows(repo)[0].id, [("A", D("50.00")), ("B", D("50.00"))])
    repo.delete_all()
    assert (repo.ledger(), repo.accounts(), repo.statements(), repo.splits()) == ([], [], [], {})


def test_database_is_encrypted_and_needs_its_key(tmp_path: Path) -> None:
    path = tmp_path / "t.db"
    repo = Repo(open_db(path, "right"))
    with repo.atomic():
        repo.add_account("PLAINTEXTNAME", service.AccountKind.BANK, "1111")
    repo.conn.close()
    raw = path.read_bytes()
    assert b"PLAINTEXTNAME" not in raw and not raw.startswith(b"SQLite format 3")
    with pytest.raises(WrongKeyError):
        open_db(path, "wrong")


def test_charges_separate_subscriptions_fees_and_small_print(repo: Repo, review: Import) -> None:
    text = CARD + (
        "05/09/2026,NETFLIX SUBSCRIPTION,649.00,Dr\n05/10/2026,NETFLIX SUBSCRIPTION,649.00,Dr\n"
        "05/11/2026,NETFLIX SUBSCRIPTION,699.00,Dr\n06/11/2026,LATE PAYMENT FEE,500.00,Dr\n"
        "06/11/2026,GST ON LATE PAYMENT FEE,90.00,Dr\n07/11/2026,FUEL SURCHARGE,30.00,Dr\n"
        "08/11/2026,FUEL SURCHARGE WAIVER,30.00,Cr\n09/11/2026,SHOP,1000.00,Dr\n"
        "10/09/2026,ZEPHYR CLUB,300.00,Dr\n10/10/2026,ZEPHYR CLUB,300.00,Dr\n"
        "10/11/2026,ZEPHYR CLUB,300.00,Dr\n05/11/2025,NETFLIX SUBSCRIPTION,99.00,Dr\n"
    )
    service.save_review(repo, review(text, "card"))
    found = service.charges(repo, 2026, 11)
    [netflix] = found.subscriptions
    assert (netflix.month, netflix.year) == (D("699.00"), D("1997.00"))  # not Nov 2025
    assert (netflix.was, netflix.was_until) == (D("649.00"), "2026-10")
    assert [(x.name, x.month) for x in found.unlabelled] == [("ZEPHYR CLUB", D("300.00"))]
    assert [(x.name, x.year) for x in found.fees] == [("Late fees", D("500.00"))]
    assert [(x.name, x.year) for x in found.hidden] == [
        ("GST on charges", D("90.00")),
        ("Surcharges", D("0.00")),  # charged, then waived
    ]
    assert service.charges(repo, 2026, 9).subscriptions[0].was == D("99.00")  # from Nov 2025


def test_saved_rows_learn_new_merchants_but_keep_the_users_choices(repo: Repo) -> None:
    text = "Date,Narration,Amount\n" + "".join(
        f"0{n}/11/2026,{name},-100.00\n"
        for n, name in enumerate(["ZEPTONOW", "AIRTEL", "ZUDIO", "LANTERN", "UPI/DECATHLON/1"], 1)
    )
    r = service.review_import(
        repo, filename="a.csv", data=text.encode(), account_kind=AccountKind.BANK
    )
    service.save_review(repo, r)
    ids = {t.description: t.id or 0 for t in repo.ledger()}
    old = {"ZEPTONOW": "Uncategorised", "AIRTEL": "Office", "ZUDIO": "Uncategorised"}
    for name, category in (old | {"UPI/DECATHLON/1": PEOPLE}).items():
        repo.set_category(ids[name], category)
    service.split(repo, ids["ZUDIO"], [("Gifts", D("40")), ("Clothes", D("60"))])
    assert service.label_again(repo) == 2
    assert {t.description: t.category for t in repo.ledger()} == {
        "ZEPTONOW": "Groceries",
        "AIRTEL": "Office",
        "ZUDIO": "Uncategorised",
        "LANTERN": "Uncategorised",
        "UPI/DECATHLON/1": "Shopping",
    }
    assert service.label_again(repo) == 0


def test_labelling_a_upi_payment_without_a_payee_changes_only_that_one(repo: Repo) -> None:
    text = "Date,Narration,Amount\n" + "".join(
        f"0{n}/11/2026,UPI/MOB/41234567890{n}/Paid via CRED,-{n}00.00\n" for n in (1, 2, 3)
    )
    r = service.review_import(
        repo, filename="a.csv", data=text.encode(), account_kind=AccountKind.BANK
    )
    service.save_review(repo, r)
    first = repo.ledger()[0].id or 0
    assert service.similar_rows(repo, first, "Rent") == []
    assert service.set_category(repo, first, "Rent", similar=True) == 1
    assert sorted(t.category for t in repo.ledger()) == ["Rent", "Uncategorised", "Uncategorised"]
    assert repo.user_rules() == []


LABELS = """Date,Narration,Amount
01/11/2026,LANTERN BOOKS 11,-100.00
02/11/2026,LANTERN BOOKS 12,-250.50
03/11/2026,LANTERN CLUB 13,-300.00
04/11/2026,UPI/MOB/412345678901/Paid via CRED,-900.00
05/11/2026,UPI/MOB/412345678902/Paid via CRED,-50.00
06/11/2026,881234,-20.00
07/11/2026,881235,-10.00
08/11/2026,SALARY NOV,5000.00
"""


def _labels(repo: Repo) -> dict[int, str]:
    return {t.txn_date.day: t.category for t in repo.ledger()}


def test_labelling_a_name_changes_only_that_name_and_can_be_undone(repo: Repo) -> None:
    r = service.review_import(
        repo, filename="a.csv", data=LABELS.encode(), account_kind=AccountKind.BANK
    )
    service.save_review(repo, r)
    before = _labels(repo)
    groups = service.to_label(repo)
    assert [(g.name, str(g.amount), len(g.rows)) for g in groups] == [
        ("UPI, no name given", "900.00", 1),
        ("LANTERN BOOKS", "350.50", 2),
        ("LANTERN CLUB", "300.00", 1),
        ("UPI, no name given", "50.00", 1),
        ("UNKNOWN", "20.00", 1),
        ("UNKNOWN", "10.00", 1),
    ]
    books = {row.id for row in groups[1].rows}
    ids, replaced = service.label_group(repo, books, "Books")
    assert set(ids) == books and _labels(repo) == before | {1: "Books", 2: "Books"}
    assert repo.user_rules() == [("LANTERN BOOKS", "Books")]
    assert service.label_group(repo, books, "Rent") == ([], {})  # already has a category
    assert service.label_again(repo) == 0

    assert service.undo_label(repo, books, "Books", replaced) == 2
    assert _labels(repo) == before and repo.user_rules() == []

    one = {groups[0].rows[0].id}
    service.label_group(repo, one, "Rent")
    assert _labels(repo) == before | {4: "Rent"} and repo.user_rules() == []


def test_undo_brings_back_an_older_rule_and_keeps_later_choices(repo: Repo) -> None:
    r = service.review_import(
        repo, filename="a.csv", data=LABELS.encode(), account_kind=AccountKind.BANK
    )
    service.save_review(repo, r)
    repo.add_rule("LANTERN BOOKS", "Gifts")
    first, second = (t.id or 0 for t in repo.ledger()[:2])
    ids, replaced = service.label_group(repo, {first, second}, "Books")
    service.set_category(repo, second, "Study", similar=False)
    assert service.undo_label(repo, set(ids), "Books", replaced) == 1
    assert (_labels(repo)[1], _labels(repo)[2]) == ("Uncategorised", "Study")
    assert repo.user_rules() == [("LANTERN BOOKS", "Gifts")]


BANK_NOV = (
    "Date,Narration,Amount\n02/11/2026,LANTERN CLUB 1,-75.00\n"
    "29/11/2026,CC PAYMENT NEFT,-500.00\n30/11/2026,LANTERN BOOKS 5,-60.00\n"
)
CARD_NOV = (
    "Date,Description,Amount,Dr/Cr\n26/10/2026,LANTERN BOOKS 1,100.00,Dr\n"
    "26/10/2026,LANTERN BOOKS 1,100.00,Dr\n03/11/2026,SWIGGY 2,200.00,Dr\n"
    "03/11/2026,SWIGGY 2,200.00,Dr\n24/11/2026,LANTERN BOOKS 3,300.00,Dr\n"
)
CARD_DEC = (
    "Date,Description,Amount,Dr/Cr\n20/11/2026,LATE POSTED 9,40.00,Dr\n"
    "25/11/2026,SWIGGY 4,50.00,Dr\n01/12/2026,PAYMENT RECEIVED,500.00,Cr\n"
    "20/12/2026,LANTERN BOOKS 6,70.00,Dr\n"
)
FILES = [
    (BANK_NOV, "bank", "1234", Period(date(2026, 11, 1), date(2026, 11, 30))),
    (CARD_NOV, "card", "9876", Period(date(2026, 10, 25), date(2026, 11, 24))),
    (CARD_DEC, "card", "9876", Period(date(2026, 11, 25), date(2026, 12, 24))),
]


def _save_all(repo: Repo) -> None:
    for text, kind, last4, period in FILES:
        r = service.review_import(
            repo,
            filename="a.csv",
            data=text.encode(),
            account_kind=AccountKind(kind),
            account_label=f"Demo {kind}",
            last4=last4,
            period=period,
        )
        service.save_review(repo, r)


def _content(repo: Repo) -> list[tuple[str, date, str, Decimal, str, bool]]:
    names = {str(a.id): a.label for a in repo.accounts()}
    return sorted(
        (names[t.account], t.txn_date, t.description, t.amount, t.category, bool(t.transfer_group))
        for t in repo.ledger()
    )


def _periods(repo: Repo) -> list[tuple[Period, bool]]:
    return sorted(
        ((s.period, s.reconciliation.verified) for s in repo.statements()),
        key=lambda x: (x[0].start, x[0].end),
    )


@pytest.mark.parametrize("months", [[11], [10], [12], [11, 10], [10, 11, 12], [12, 11, 11]])
def test_a_reset_month_comes_back_exactly_when_imported_again(
    repo: Repo, months: list[int]
) -> None:
    _save_all(repo)
    content, periods = _content(repo), _periods(repo)
    assert any(linked for *_, linked in content)
    for month in months:
        service.reset_month(repo, 2026, month)
        assert not [t for t in repo.ledger() if t.txn_date.month == month]
    assert _content(repo) != content
    _save_all(repo)
    assert _content(repo) == content and _periods(repo) == periods


def test_reset_keeps_the_other_days_and_says_what_goes(repo: Repo) -> None:
    _save_all(repo)
    first = next(t.id or 0 for t in repo.ledger() if t.description.startswith("SWIGGY 2"))
    service.set_note(repo, first, "team lunch")
    before = _content(repo)
    plan = service.month_reset(repo, 2026, 11)
    assert _content(repo) == before  # looking changes nothing
    assert (len(plan.rows), plan.by_hand, len(plan.statements)) == (8, 1, 3)
    assert [a.kind for a in plan.emptied] == [AccountKind.BANK]

    service.reset_month(repo, 2026, 11)
    kept = [(t.txn_date.month, t.amount) for t in repo.ledger()]
    assert kept == [(10, D("-100")), (10, D("-100")), (12, D("500")), (12, D("-70"))]
    assert all(t.transfer_group is None for t in repo.ledger())
    assert _periods(repo) == [
        (Period(date(2026, 10, 25), date(2026, 10, 31)), False),
        (Period(date(2026, 12, 1), date(2026, 12, 24)), False),
    ]
    assert [a.kind for a in repo.accounts()] == [AccountKind.CARD]


def test_reset_inside_one_long_statement_keeps_both_ends(repo: Repo) -> None:
    text = "Date,Narration,Amount\n" + "".join(
        f"15/{m}/2026,LANTERN {name},-{m}.00\n" for m, name in ((10, "A"), (11, "B"), (12, "C"))
    )
    whole = Period(date(2026, 10, 10), date(2026, 12, 20))

    def save() -> None:
        r = service.review_import(
            repo,
            filename="a.csv",
            data=text.encode(),
            account_kind=AccountKind.BANK,
            period=whole,
        )
        assert service.save_review(repo, r) is not None

    save()
    service.reset_month(repo, 2026, 11)
    assert [t.txn_date.month for t in repo.ledger()] == [10, 12]
    service.reset_month(repo, 2026, 10)  # must not take December, which is its own part now
    assert [t.txn_date.month for t in repo.ledger()] == [12]
    save()
    assert [t.txn_date.month for t in repo.ledger()] == [10, 11, 12]
    assert [s.period for s in repo.statements()] == [whole]
