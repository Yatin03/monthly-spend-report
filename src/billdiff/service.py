"""Use cases. Glues pure core functions to the repository. No SQL, no HTTP here."""

from __future__ import annotations

import hashlib
import secrets
from collections import defaultdict
from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal
from statistics import median

from billdiff.core.categorise import (
    DEFAULT_RULES,
    PEOPLE,
    UNCATEGORISED,
    Rule,
    categorise,
    merchant_of,
)
from billdiff.core.classify import Kind, classify, spending_amount
from billdiff.core.compare import SpendRow, Waterfall, what_changed
from billdiff.core.coverage import MonthCoverage, coverage_for_month
from billdiff.core.dedupe import rows_to_add
from billdiff.core.match import find_transfer_pairs
from billdiff.core.reconcile import reconcile_bank, reconcile_card
from billdiff.core.types import AccountKind, ParsedStatement, Period, Reconciliation, Txn
from billdiff.parsers import parse_file
from billdiff.store.repo import Repo

ZERO = Decimal("0.00")


@dataclass(slots=True)
class LedgerRow:
    txn: Txn
    kind: Kind
    account_kind: AccountKind
    account_label: str
    merchant: str


@dataclass(slots=True)
class ImportReview:
    """Everything the user sees before anything is saved. Held in memory only."""

    token: str
    filename: str
    file_hash: str
    account_label: str
    account_kind: AccountKind
    last4: str
    existing_account_id: int | None
    parsed: ParsedStatement
    new_rows: list[Txn]
    duplicate_rows: int
    reconciliation: Reconciliation
    transfer_pairs: list[tuple[Txn, Txn]]
    warnings: list[str] = field(default_factory=list)
    already_imported: bool = False


def user_rules_and_defaults(repo: Repo) -> tuple[Rule, ...]:
    return tuple(Rule(p, c) for p, c in repo.user_rules()) + DEFAULT_RULES


def review_import(
    repo: Repo,
    *,
    filename: str,
    data: bytes,
    account_label: str,
    account_kind: AccountKind,
    last4: str,
    mapping: dict[str, str] | None = None,
    period: Period | None = None,
) -> ImportReview:
    file_hash = hashlib.sha256(data).hexdigest()
    accounts = {(a.kind, a.last4): a for a in repo.accounts()}
    existing = accounts.get((account_kind, last4))
    placeholder = str(existing.id) if existing else "new"

    parsed = parse_file(
        filename,
        data,
        account_key=placeholder,
        account_label=account_label,
        kind=account_kind,
        last4=last4,
        mapping=mapping,
    )
    saved_mapping = repo.get_mapping(parsed.signature)
    if mapping is None and saved_mapping and saved_mapping != parsed.mapping:
        parsed = parse_file(
            filename,
            data,
            account_key=placeholder,
            account_label=account_label,
            kind=account_kind,
            last4=last4,
            mapping=saved_mapping,
        )
    warnings: list[str] = []
    # A CSV only shows its rows, so the user may state the statement period.
    # Coverage is judged on that period, and rows outside it are flagged.
    if period is not None:
        outside = [t for t in parsed.txns if not period.start <= t.txn_date <= period.end]
        if outside:
            warnings.append(f"{len(outside)} row(s) fall outside the stated period.")
        parsed = replace(parsed, period=period)

    stored = repo.stored_for_account(existing.id) if existing else []
    stored_period = _envelope(repo, existing.id) if existing else None
    new_rows = rows_to_add(stored, parsed.txns, stored_period, parsed.period)

    recon = _statement_reconciliation(parsed)
    kinds = {str(a.id): a.kind for a in repo.accounts()}
    kinds[placeholder] = account_kind
    unlinked = [t for t in repo.ledger() if t.transfer_group is None] + new_rows
    pairs = [p for p in find_transfer_pairs(unlinked, kinds) if any(t in new_rows for t in p)]

    if not new_rows and stored:
        warnings.append("Every row is already in your ledger.")
    if mapping is None and saved_mapping is None:
        warnings.append("Columns were detected automatically. Check the mapping before saving.")

    return ImportReview(
        token=secrets.token_urlsafe(16),
        filename=filename,
        file_hash=file_hash,
        account_label=account_label,
        account_kind=account_kind,
        last4=last4,
        existing_account_id=existing.id if existing else None,
        parsed=parsed,
        new_rows=new_rows,
        duplicate_rows=len(parsed.txns) - len(new_rows),
        reconciliation=recon,
        transfer_pairs=pairs,
        warnings=warnings,
        already_imported=repo.has_file(file_hash),
    )


def save_review(repo: Repo, review: ImportReview) -> int | None:
    """Write a reviewed import. Returns the statement id, or None when nothing was saved."""
    if review.already_imported:
        return None
    account_id = review.existing_account_id or repo.ensure_account(
        review.account_label, review.account_kind, review.last4
    )
    rules = user_rules_and_defaults(repo)
    period = review.parsed.period
    statement_id = repo.add_statement(account_id, period, review.file_hash, review.reconciliation)
    categories = [categorise(t.description, rules) for t in review.new_rows]
    repo.add_transactions(account_id, statement_id, review.new_rows, categories)
    repo.save_mapping(review.parsed.signature, dict(review.parsed.mapping))
    _link_transfers(repo)
    return statement_id


def _link_transfers(repo: Repo) -> None:
    kinds = {str(a.id): a.kind for a in repo.accounts()}
    unlinked = [t for t in repo.ledger() if t.transfer_group is None]
    for out, inn in find_transfer_pairs(unlinked, kinds):
        group = f"TG-{secrets.token_hex(4)}"
        assert out.id is not None and inn.id is not None
        repo.set_transfer_group((out.id, inn.id), group)


def _statement_reconciliation(parsed: ParsedStatement) -> Reconciliation:
    amounts = [t.amount for t in parsed.txns]
    if parsed.kind == AccountKind.BANK:
        return reconcile_bank(parsed.opening, parsed.closing, amounts)
    # Card CSV exports carry no totals, so the statement is honestly marked not verified.
    return reconcile_card(
        previous_due=None, purchases=ZERO, charges=ZERO, payments=ZERO, credits=ZERO, total_due=None
    )


def _envelope(repo: Repo, account_id: int) -> Period | None:
    periods = [s.period for s in repo.statements() if s.account_id == account_id]
    if not periods:
        return None
    return Period(min(p.start for p in periods), max(p.end for p in periods))


# --- read side ---------------------------------------------------------------------


def ledger_rows(repo: Repo) -> list[LedgerRow]:
    accounts = {str(a.id): a for a in repo.accounts()}
    out: list[LedgerRow] = []
    for t in repo.ledger():
        acct = accounts[t.account]
        kind = classify(t, acct.kind)
        out.append(
            LedgerRow(
                txn=t,
                kind=kind,
                account_kind=acct.kind,
                account_label=acct.label,
                merchant=merchant_of(t.description),
            )
        )
    return out


def coverage(repo: Repo, year: int, month: int) -> MonthCoverage:
    labels: dict[str, list[Period]] = defaultdict(list)
    accounts = {a.id: a.label for a in repo.accounts()}
    for s in repo.statements():
        labels[accounts[s.account_id]].append(s.period)
    for a in accounts.values():
        labels.setdefault(a, [])
    return coverage_for_month(year, month, dict(labels))


@dataclass(slots=True)
class MonthSummary:
    year: int
    month: int
    income: Decimal
    spending: Decimal
    people: Decimal
    fees: Decimal
    net: Decimal
    complete: bool
    missing_accounts: tuple[str, ...]


def _in_month(d: date, year: int, month: int) -> bool:
    return d.year == year and d.month == month


def month_summary(repo: Repo, year: int, month: int) -> MonthSummary:
    income = spending = people = fees = ZERO
    for row in ledger_rows(repo):
        if not _in_month(row.txn.txn_date, year, month):
            continue
        if row.kind == Kind.INCOME:
            income += row.txn.amount
        elif row.kind in (Kind.SPENDING, Kind.FEE, Kind.REFUND):
            amt = spending_amount(row.kind, row.txn.amount)
            if row.txn.category == PEOPLE:
                people += amt
            else:
                spending += amt
                if row.kind == Kind.FEE:
                    fees += amt
    cov = coverage(repo, year, month)
    return MonthSummary(
        year,
        month,
        income,
        spending,
        people,
        fees,
        income - spending - people,
        cov.complete,
        cov.missing_accounts,
    )


def spend_rows(repo: Repo, year: int, month: int) -> list[SpendRow]:
    rows = []
    for row in ledger_rows(repo):
        if not _in_month(row.txn.txn_date, year, month):
            continue
        if row.kind not in (Kind.SPENDING, Kind.FEE, Kind.REFUND) or row.txn.category == PEOPLE:
            continue
        rows.append(
            SpendRow(row.txn.category, row.merchant, spending_amount(row.kind, row.txn.amount))
        )
    return rows


def changes(repo: Repo, prev: tuple[int, int], cur: tuple[int, int]) -> Waterfall | None:
    """Waterfall between two months, only when both are complete. Partial months are refused."""
    if not (coverage(repo, *prev).complete and coverage(repo, *cur).complete):
        return None
    return what_changed(spend_rows(repo, *prev), spend_rows(repo, *cur))


def checks(repo: Repo) -> dict[str, list[dict[str, object]]]:
    rows = ledger_rows(repo)
    spending = [r for r in rows if r.kind in (Kind.SPENDING, Kind.FEE) and r.txn.category != PEOPLE]
    out: dict[str, list[dict[str, object]]] = {
        "duplicates": [],
        "unusual": [],
        "unmatched_card_payments": [],
        "not_verified": [],
        "uncategorised": [],
    }
    for i, a in enumerate(spending):
        for b in spending[i + 1 :]:
            if (
                a.merchant == b.merchant
                and a.txn.amount == b.txn.amount
                and 0 < abs((a.txn.txn_date - b.txn.txn_date).days) <= 3
            ):
                out["duplicates"].append(_row_view(a))
                out["duplicates"].append(_row_view(b))
    by_merchant: dict[str, list[Decimal]] = defaultdict(list)
    for r in spending:
        by_merchant[r.merchant].append(-r.txn.amount)
    for r in spending:
        history = by_merchant[r.merchant]
        if len(history) >= 4:
            others = list(history)
            others.remove(-r.txn.amount)
            if others and -r.txn.amount > 3 * Decimal(median(others)):
                out["unusual"].append(_row_view(r))
    for r in rows:
        if r.kind == Kind.CARD_PAYMENT_UNMATCHED:
            out["unmatched_card_payments"].append(_row_view(r))
        if r.txn.category == UNCATEGORISED and r.kind == Kind.SPENDING:
            out["uncategorised"].append(_row_view(r))
    for s in repo.statements():
        if not s.reconciliation.verified:
            out["not_verified"].append(
                {
                    "statement_id": s.id,
                    "period": s.period.start.isoformat(),
                    "reason": s.reconciliation.reason or "totals do not match",
                }
            )
    return out


def _row_view(r: LedgerRow) -> dict[str, object]:
    return {
        "id": r.txn.id,
        "date": r.txn.txn_date.isoformat(),
        "description": r.txn.description,
        "amount": str(r.txn.amount),
        "account": r.account_label,
        "category": r.txn.category,
        "kind": r.kind.value,
    }


def transaction_view(r: LedgerRow) -> dict[str, object]:
    return _row_view(r)


def apply_category(
    repo: Repo, txn_id: int, category: str, *, pattern: str | None, similar: bool
) -> int:
    """Recategorise one row. When asked, also recategorise rows with the same merchant key."""
    rows = {r.txn.id: r for r in ledger_rows(repo)}
    target = rows[txn_id]
    repo.update_txn(txn_id, category=category)
    changed = 1
    if similar:
        key = pattern or target.merchant
        for other in rows.values():
            if (
                other.txn.id != txn_id
                and other.merchant == target.merchant
                and other.txn.category != category
            ):
                assert other.txn.id is not None
                repo.update_txn(other.txn.id, category=category)
                changed += 1
        repo.add_rule(key, category)
    return changed


def similar_count(repo: Repo, txn_id: int, category: str) -> int:
    """Rows with the same merchant that would change if this one became `category`."""
    rows = {r.txn.id: r for r in ledger_rows(repo)}
    target = rows[txn_id]
    return sum(
        1
        for r in rows.values()
        if r.txn.id != txn_id and r.merchant == target.merchant and r.txn.category != category
    )


def recurring(repo: Repo) -> list[dict[str, object]]:
    """Standing charges: a merchant seen in 3+ months with its amount within 15% of its lowest.

    A rise within that band is shown as a price rise rather than hidden.
    """
    series: dict[str, list[tuple[str, Decimal]]] = defaultdict(list)
    for r in ledger_rows(repo):
        if r.kind not in (Kind.SPENDING, Kind.REFUND) or r.txn.category in (PEOPLE, UNCATEGORISED):
            continue
        series[r.merchant].append((r.txn.txn_date.strftime("%Y-%m"), -r.txn.amount))
    out = []
    for merchant, points in sorted(series.items()):
        points.sort()
        months = {m for m, _ in points}
        amounts = [a for _, a in points]
        lowest, highest = min(amounts), max(amounts)
        if len(months) < 3 or highest > lowest * Decimal("1.15"):
            continue
        first, last = points[0][1], points[-1][1]
        out.append(
            {
                "merchant": merchant,
                "months": len(months),
                "first": str(first),
                "latest": str(last),
                "rise": str(last - first),
                "price_rise": last > first,
            }
        )
    return out


def fees(repo: Repo) -> list[dict[str, object]]:
    return [_row_view(r) for r in ledger_rows(repo) if r.kind == Kind.FEE]


def delete_everything(repo: Repo) -> None:
    repo.delete_all()
