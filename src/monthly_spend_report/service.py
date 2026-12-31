"""Use cases. Glues pure core functions to the repository. No SQL, no HTTP here."""

from __future__ import annotations

import hashlib
import re
import secrets
from collections import defaultdict
from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal

from monthly_spend_report.core import checks as rules
from monthly_spend_report.core.categorise import (
    NO_NAME,
    PEOPLE,
    UNCATEGORISED,
    Rule,
    categorise,
    looks_like_person,
    merchant_of,
)
from monthly_spend_report.core.classify import SPEND_KINDS, Kind, classify, spending_amount
from monthly_spend_report.core.compare import SpendRow, Waterfall, what_changed
from monthly_spend_report.core.coverage import (
    MonthCoverage,
    coverage_for_month,
    covers,
    month_period,
    without,
)
from monthly_spend_report.core.dedupe import rows_to_add
from monthly_spend_report.core.fees import FEE_TYPES, FeeType, fee_type
from monthly_spend_report.core.match import find_transfer_pairs
from monthly_spend_report.core.reconcile import reconcile_bank, reconcile_card
from monthly_spend_report.core.types import (
    AccountKind,
    ParsedStatement,
    Period,
    Reconciliation,
    Txn,
)
from monthly_spend_report.parsers import parse_file
from monthly_spend_report.store.repo import Account, Repo, StoredStatement, free_name

ZERO = Decimal("0.00")


class NoSuchTransaction(LookupError):
    """The transaction id is not in the ledger."""


@dataclass(frozen=True, slots=True)
class CardTotals:
    """Printed on a card statement; CSV exports leave them out, so the user can type them."""

    previous_due: Decimal | None = None
    total_due: Decimal | None = None
    due_date: date | None = None


@dataclass(slots=True)
class LedgerRow:
    txn: Txn
    kind: Kind
    account: Account
    merchant: str
    parts: list[tuple[str, Decimal]]  # (category, signed amount); more than one when split

    @property
    def account_label(self) -> str:
        return account_name(self.account)

    @property
    def id(self) -> int:
        assert self.txn.id is not None
        return self.txn.id

    @property
    def month(self) -> str:
        return self.txn.txn_date.strftime("%Y-%m")


@dataclass(slots=True)
class ImportReview:
    """Everything the user sees before anything is saved. Held in memory only."""

    token: str
    filename: str
    file_hash: str
    parsed: ParsedStatement
    totals: CardTotals
    new_rows: list[Txn]
    reconciliation: Reconciliation
    transfer_pairs: list[tuple[Txn, Txn]]
    warnings: list[str] = field(default_factory=list)
    already_imported: bool = False
    named: bool = False  # the user typed or chose the account name
    new_account: bool = True

    @property
    def duplicate_rows(self) -> int:
        return len(self.parsed.txns) - len(self.new_rows)


def account_name(account: Account) -> str:
    return account.label


# --- importing -----------------------------------------------------------------------


def review_import(
    repo: Repo,
    *,
    filename: str,
    data: bytes,
    account_label: str = "",
    account_kind: AccountKind | None = None,
    last4: str = "",
    mapping: dict[str, str] | None = None,
    period: Period | None = None,
    totals: CardTotals | None = None,
    password: str = "",
) -> ImportReview:
    """Whatever is not given is read from the file. The password is used once and not kept.

    Giving `totals`, even empty ones, means the user has seen the printed dues and corrected them.
    """
    if last4 and not re.fullmatch(r"[0-9]{4}", last4):
        raise ValueError("last4 must be four digits")
    file_hash = hashlib.sha256(data).hexdigest()
    parsed = parse_file(
        filename,
        data,
        account_label=account_label,
        kind=account_kind,
        last4=last4,
        mapping=mapping,
        remembered=repo.get_mapping,
        password=password,
    )
    named = bool(account_label)
    existing = _find_account(repo, parsed, named)
    key = str(existing.id) if existing else "new"
    label = parsed.account_label
    if not named:
        taken = {a.label for a in repo.accounts()}
        label = account_name(existing) if existing else free_name(label, taken)
    parsed = replace(
        parsed, account_label=label, txns=[replace(t, account=key) for t in parsed.txns]
    )
    warnings = []
    # A file may only show its rows, so the user can state the period it was exported for.
    if period is not None:
        outside = [t for t in parsed.txns if not period.start <= t.txn_date <= period.end]
        if outside:
            warnings.append(f"{len(outside)} row(s) fall outside the period you gave.")
        parsed = replace(
            parsed,
            period=Period(
                min(period.start, parsed.period.start), max(period.end, parsed.period.end)
            ),
        )
    if parsed.skipped_rows:
        warnings.append(f"{parsed.skipped_rows} line(s) without a date or amount were skipped.")
    if parsed.mapping.get("positive_means") == "out" and mapping is None:
        warnings.append("Plain positive amounts were read as purchases. Check the preview.")

    totals = totals or CardTotals(parsed.previous_due, parsed.total_due, parsed.due_date)
    new_rows = _new_rows(repo, existing, parsed)
    if not new_rows:
        warnings.append("Every row is already in your ledger.")
    kinds = {str(a.id): a.kind for a in repo.accounts()} | {key: parsed.kind}
    unlinked = [t for t in repo.ledger() if t.transfer_group is None] + new_rows
    fresh = {id(t) for t in new_rows}
    pairs = [
        p for p in find_transfer_pairs(unlinked, kinds) if id(p[0]) in fresh or id(p[1]) in fresh
    ]
    return ImportReview(
        token=secrets.token_urlsafe(16),
        filename=filename,
        file_hash=file_hash,
        parsed=parsed,
        totals=totals,
        new_rows=new_rows,
        reconciliation=_reconcile(parsed, totals),
        transfer_pairs=pairs,
        warnings=warnings,
        already_imported=repo.has_file(file_hash),
        named=named,
        new_account=existing is None,
    )


def save_review(repo: Repo, review: ImportReview) -> int | None:
    """Write a reviewed import. Returns the statement id, or None if the file is already saved.

    New rows are worked out again here: another file from the same review may have been saved
    since, and both could hold the same transactions.
    """
    if repo.has_file(review.file_hash):
        return None
    parsed = review.parsed
    with repo.atomic():
        account = _find_account(repo, parsed, review.named)
        new_rows = _new_rows(repo, account, parsed)
        if account is None:
            account_id = repo.add_account(parsed.account_label, parsed.kind, parsed.last4)
        else:
            account_id = account.id
            label = parsed.account_label if review.named else account.label
            taken = {a.last4 for a in repo.accounts() if a.kind == account.kind}
            learn = parsed.last4 and not account.number_known and parsed.last4 not in taken
            last4 = parsed.last4 if learn else account.last4
            repo.update_account(account_id, label, last4)
        statement_id = repo.add_statement(
            account_id,
            parsed.period,
            review.file_hash,
            review.reconciliation,
            review.totals.total_due,
            review.totals.due_date,
        )
        repo.absorb_cuts(statement_id)
        category_rules = _category_rules(repo)
        categories = [categorise(t.description, category_rules) for t in new_rows]
        repo.add_transactions(account_id, statement_id, new_rows, categories)
        repo.save_mapping(parsed.signature, parsed.mapping)
        _link_transfers(repo)
    return statement_id


def _find_account(repo: Repo, parsed: ParsedStatement, named: bool) -> Account | None:
    """The user's choice of name first, then the account number, then the bank's name."""
    same_kind = [a for a in repo.accounts() if a.kind == parsed.kind]
    by_name = next((a for a in same_kind if a.label == parsed.account_label), None)
    if named and by_name:
        return by_name
    by_number = next((a for a in same_kind if parsed.last4 and a.last4 == parsed.last4), None)
    if by_number:
        return by_number
    if by_name and not (parsed.last4 and by_name.number_known):
        return by_name
    return None


def _new_rows(repo: Repo, account: Account | None, parsed: ParsedStatement) -> list[Txn]:
    if account is None:
        return list(parsed.txns)
    periods = [s.period for s in repo.statements() if s.account_id == account.id]
    if not periods:
        return list(parsed.txns)
    envelope = Period(min(p.start for p in periods), max(p.end for p in periods))
    return rows_to_add(repo.ledger(account.id), parsed.txns, envelope, parsed.period)


def _link_transfers(repo: Repo) -> None:
    kinds = {str(a.id): a.kind for a in repo.accounts()}
    unlinked = [t for t in repo.ledger() if t.transfer_group is None]
    for out, inn in find_transfer_pairs(unlinked, kinds):
        assert out.id is not None and inn.id is not None
        repo.set_transfer_group((out.id, inn.id), f"TG-{secrets.token_hex(4)}")


def _reconcile(parsed: ParsedStatement, totals: CardTotals) -> Reconciliation:
    home = [t for t in parsed.txns if t.currency == "INR"]
    if parsed.kind == AccountKind.BANK:
        return reconcile_bank(parsed.opening, parsed.closing, [t.amount for t in home])
    sums: dict[str, Decimal] = defaultdict(lambda: ZERO)
    for t in home:
        kind = classify(t, AccountKind.CARD)
        if t.amount < 0:
            sums["charges" if kind == Kind.FEE else "purchases"] -= t.amount
        else:
            is_payment = kind == Kind.CARD_PAYMENT_UNMATCHED
            sums["payments" if is_payment else "credits"] += t.amount
    return reconcile_card(
        previous_due=totals.previous_due,
        purchases=sums["purchases"],
        charges=sums["charges"],
        payments=sums["payments"],
        credits=sums["credits"],
        total_due=totals.total_due,
    )


def _category_rules(repo: Repo) -> tuple[Rule, ...]:
    return tuple(Rule(p, c) for p, c in repo.user_rules())


def label_again(repo: Repo) -> int:
    """Let rows saved by an earlier version use merchants learned since. Returns how many changed.

    Only labels the app gave by itself are touched, and never one the user split.
    """
    own, split_ids, changed = dict(repo.user_rules()), set(repo.splits()), 0
    with repo.atomic():
        for t in repo.ledger():
            unsure = t.category == UNCATEGORISED or (
                t.category == PEOPLE and looks_like_person(t.description.upper())
            )
            if t.id is None or t.id in split_ids or not unsure:
                continue
            if merchant_of(t.description) in own:  # the user has already decided about this name
                continue
            category = categorise(t.description)
            if category not in (UNCATEGORISED, t.category):
                repo.set_category(t.id, category)
                changed += 1
    return changed


# --- reading -------------------------------------------------------------------------


def ledger_rows(repo: Repo, account: str = "") -> list[LedgerRow]:
    """Every row, or only those of the account with this name."""
    rows = _all_rows(repo)
    return [r for r in rows if r.account_label == account] if account else rows


def _all_rows(repo: Repo) -> list[LedgerRow]:
    accounts = {str(a.id): a for a in repo.accounts()}
    splits = repo.splits()
    return [
        LedgerRow(
            txn=t,
            kind=classify(t, accounts[t.account].kind),
            account=accounts[t.account],
            merchant=merchant_of(t.description),
            parts=splits.get(t.id or 0) or [(t.category, t.amount)],
        )
        for t in repo.ledger()
    ]


def _periods(repo: Repo) -> dict[str, list[Period]]:
    names = {a.id: account_name(a) for a in repo.accounts()}
    out: dict[str, list[Period]] = {name: [] for name in names.values()}
    for s in repo.statements():
        out[names[s.account_id]].append(s.period)
    return out


def coverage(repo: Repo, year: int, month: int, account: str = "") -> MonthCoverage:
    periods = _periods(repo)
    if account:
        periods = {account: periods.get(account, [])}
    return coverage_for_month(year, month, periods)


def months(repo: Repo) -> list[str]:
    """Every month from the first statement to the last, so a gap in the middle is visible."""
    periods = [s.period for s in repo.statements()]
    if not periods:
        return []
    first, last = min(p.start for p in periods), max(p.end for p in periods)
    span = range(first.year * 12 + first.month - 1, last.year * 12 + last.month)
    return [f"{n // 12}-{n % 12 + 1:02d}" for n in span]


def account_coverage(repo: Repo) -> list[dict[str, object]]:
    periods, statements = _periods(repo), repo.statements()
    out: list[dict[str, object]] = []
    for a in repo.accounts():
        cells = {}
        for m in months(repo):
            target = month_period(int(m[:4]), int(m[5:]))
            own = periods[account_name(a)]
            touched = [s for s in statements if s.account_id == a.id and s.period.intersect(target)]
            full = covers(own, target)
            cells[m] = {
                "status": "full" if full else "partial" if touched else "missing",
                "verified": bool(touched) and all(s.reconciliation.verified for s in touched),
            }
        out.append({"name": account_name(a), "kind": a.kind.value, "months": cells})
    return out


@dataclass(slots=True)
class MonthSummary:
    income: Decimal = ZERO
    spending: Decimal = ZERO
    people: Decimal = ZERO
    fees: Decimal = ZERO
    other_credits: Decimal = ZERO
    foreign: dict[str, Decimal] = field(default_factory=dict)

    @property
    def net(self) -> Decimal:
        return self.income - self.spending - self.people


def month_summary(repo: Repo, year: int, month: int, account: str = "") -> MonthSummary:
    out = MonthSummary()
    for row in ledger_rows(repo, account):
        if row.month != f"{year}-{month:02d}":
            continue
        if row.kind == Kind.INCOME:
            out.income += row.txn.amount
        elif row.kind == Kind.OTHER_CREDIT:
            out.other_credits += row.txn.amount
        elif row.kind == Kind.FOREIGN:
            code = row.txn.currency
            out.foreign[code] = out.foreign.get(code, ZERO) - row.txn.amount
        elif row.kind in SPEND_KINDS:
            for category, amount in row.parts:
                spend = spending_amount(row.kind, amount)
                if category == PEOPLE:
                    out.people += spend
                else:
                    out.spending += spend
            if row.kind == Kind.FEE:
                out.fees -= row.txn.amount
    return out


def _spending(rows: list[LedgerRow]) -> list[SpendRow]:
    return [
        SpendRow(category, row.merchant, spending_amount(row.kind, amount))
        for row in rows
        if row.kind in SPEND_KINDS
        for category, amount in row.parts
        if category != PEOPLE
    ]


def spend_rows(repo: Repo, year: int, month: int, account: str = "") -> list[SpendRow]:
    return _spending([r for r in ledger_rows(repo, account) if r.month == f"{year}-{month:02d}"])


def in_statement(row: LedgerRow, statement: StoredStatement) -> bool:
    """By date, not by source file: an overlapping row is stored under the first file only."""
    period = statement.period
    return row.account.id == statement.account_id and period.start <= row.txn.txn_date <= period.end


def changes(
    repo: Repo, prev: tuple[int, int], cur: tuple[int, int], account: str = ""
) -> Waterfall | None:
    """Waterfall between two months, or None unless both are complete."""
    if not all(coverage(repo, *m, account).complete for m in (prev, cur)):
        return None
    return what_changed(spend_rows(repo, *prev, account), spend_rows(repo, *cur, account))


def statement_changes(repo: Repo, prev_id: int, cur_id: int) -> Waterfall:
    """Waterfall between two statements of the same card or bank account."""
    found = {s.id: s for s in repo.statements()}
    prev, cur = found.get(prev_id), found.get(cur_id)
    if prev is None or cur is None:
        raise ValueError("no such statement")
    if prev_id == cur_id or prev.account_id != cur.account_id:
        raise ValueError("choose two different statements from the same account")
    rows = ledger_rows(repo)
    return what_changed(
        _spending([r for r in rows if in_statement(r, prev)]),
        _spending([r for r in rows if in_statement(r, cur)]),
    )


@dataclass(frozen=True, slots=True)
class CardDue:
    account: str
    period: Period
    total_due: Decimal
    remaining: Decimal
    due_date: date | None
    verified: bool
    gap: Decimal | None


def card_dues(repo: Repo) -> list[CardDue]:
    """The latest printed due for each card, less payments made since that statement closed."""
    rows = ledger_rows(repo)
    out = []
    for a in repo.accounts():
        printed = [s for s in repo.statements() if s.account_id == a.id and s.total_due is not None]
        if not printed:
            continue
        s = printed[-1]
        assert s.total_due is not None
        paid = sum(
            (
                r.txn.amount
                for r in rows
                if r.account.id == a.id
                and r.kind in (Kind.TRANSFER, Kind.CARD_PAYMENT_UNMATCHED)
                and r.txn.txn_date > s.period.end
            ),
            ZERO,
        )
        rec = s.reconciliation
        out.append(
            CardDue(
                account_name(a),
                s.period,
                s.total_due,
                max(ZERO, s.total_due - paid),
                s.due_date,
                rec.verified,
                rec.gap,
            )
        )
    return sorted(out, key=lambda d: -d.remaining)


@dataclass(frozen=True, slots=True)
class Flow:
    """Money moving from one name to another, and the query that finds its transactions."""

    source: str
    target: str
    amount: Decimal
    query: dict[str, str] | None = None


BEYOND, LEFT = "Spent beyond money in", "Left over"


def flows(repo: Repo, year: int, month: int, account: str = "") -> dict[str, list[Flow]]:
    """The month as money in and out, account to category, and category to merchant.

    Names paid back more than they took cannot be drawn as a flow, so they are kept apart in
    "refunded". Together with it, each picture adds up to the month's spending exactly.
    """
    when = f"{year}-{month:02d}"
    pairs: dict[str, dict[tuple[str, str], Decimal]] = {
        "accounts": defaultdict(lambda: ZERO),
        "merchants": defaultdict(lambda: ZERO),
    }
    totals: dict[str, Decimal] = defaultdict(lambda: ZERO)
    for r in ledger_rows(repo, account):
        if r.month != when or r.kind not in SPEND_KINDS:
            continue
        for category, amount in r.parts:
            spend = spending_amount(r.kind, amount)
            totals[category] += spend
            if category != PEOPLE:
                pairs["accounts"][r.account_label, category] += spend
                pairs["merchants"][category, r.merchant] += spend

    def spent(**names: str) -> dict[str, str]:
        return {"month": when, "spend": "true", **names}

    s = month_summary(repo, year, month, account)
    into = [
        Flow("Income", when, s.income, {"month": when, "kind": Kind.INCOME.value}),
        Flow(
            "Not labelled as income",
            when,
            s.other_credits,
            {"month": when, "kind": Kind.OTHER_CREDIT.value},
        ),
    ]
    into += [Flow(f"{c} refunds", when, -v, spent(category=c)) for c, v in totals.items() if v < 0]
    out = [Flow(when, c, v, spent(category=c)) for c, v in totals.items()]
    left = sum((f.amount for f in into), ZERO) - sum((f.amount for f in out if f.amount > 0), ZERO)
    into.append(Flow(BEYOND, when, -left))
    out.append(Flow(when, LEFT, left))
    found = {
        "in_out": into + out,
        "accounts": [
            Flow(a, c, v, spent(account=a, category=c)) for (a, c), v in pairs["accounts"].items()
        ],
        "merchants": [
            Flow(c, m, v, spent(category=c, merchant=m)) for (c, m), v in pairs["merchants"].items()
        ],
    }
    refunded = {
        f"{name}_refunded": sorted((f for f in found[name] if f.amount < 0), key=lambda f: f.amount)
        for name in ("accounts", "merchants")
    }
    drawn = {
        name: sorted((f for f in links if f.amount > 0), key=lambda f: -f.amount)
        for name, links in found.items()
    }
    return drawn | refunded


def _charges(rows: list[LedgerRow]) -> list[rules.Charge]:
    return [
        rules.Charge(r.id, r.txn.txn_date, r.merchant, -r.txn.amount)
        for r in rows
        if r.kind == Kind.SPENDING and r.txn.category not in (PEOPLE, "Cash")
    ]


def checks(repo: Repo) -> dict[str, list[LedgerRow]]:
    rows = ledger_rows(repo)
    charges = _charges(rows)
    found = {
        "duplicates": rules.possible_duplicates(charges),
        "unusual": rules.unusual_amounts(charges),
        "new_merchants": rules.new_merchants(charges),
        "unmatched_card_payments": {r.id for r in rows if r.kind == Kind.CARD_PAYMENT_UNMATCHED},
        "uncategorised": {
            r.id
            for r in rows
            if r.kind == Kind.OTHER_CREDIT
            or (r.kind == Kind.SPENDING and any(c == UNCATEGORISED for c, _ in r.parts))
        },
    }
    return {name: [r for r in rows if r.id in ids] for name, ids in found.items()}


def unverified(repo: Repo) -> list[dict[str, object]]:
    names = {a.id: account_name(a) for a in repo.accounts()}
    return [
        {
            "account": names[s.account_id],
            "start": s.period.start.isoformat(),
            "end": s.period.end.isoformat(),
            "expected": str(s.reconciliation.expected),
            "stated": None if s.reconciliation.stated is None else str(s.reconciliation.stated),
            "gap": None if s.reconciliation.gap is None else str(s.reconciliation.gap),
            "reason": s.reconciliation.reason or "The printed total does not match the rows.",
        }
        for s in sorted(repo.statements(), key=lambda s: -abs(s.reconciliation.gap or ZERO))
        if not s.reconciliation.verified
    ]


def recurring(repo: Repo, account: str = "") -> list[rules.Standing]:
    return rules.standing_charges(_charges(ledger_rows(repo, account)))


SUBSCRIPTIONS = "Subscriptions"


@dataclass(slots=True)
class ChargeLine:
    name: str
    month: Decimal = ZERO  # in the chosen month
    year: Decimal = ZERO  # in the twelve months that end with it
    ids: list[int] = field(default_factory=list)
    account: str = ""  # the card or account that paid last
    was: Decimal | None = None  # the last different monthly price
    was_until: str = ""


@dataclass(frozen=True, slots=True)
class Charges:
    first_month: str
    subscriptions: list[ChargeLine]
    unlabelled: list[ChargeLine]  # charged every month, but the user has not said what they are
    fees: list[ChargeLine]
    hidden: list[ChargeLine]


def fee_of(row: LedgerRow) -> FeeType | None:
    """The fee behind a row. A waived or reversed fee counts too, and takes the total down."""
    return fee_type(row.txn.description) if row.kind in (Kind.FEE, Kind.REFUND) else None


def charges(repo: Repo, year: int, month: int, account: str = "") -> Charges:
    """Subscriptions, fees and small print, as charged. Nothing is estimated or projected."""
    last = f"{year}-{month:02d}"
    first = f"{year - 1}-{month + 1:02d}" if month < 12 else f"{year}-01"
    everything = ledger_rows(repo, account)
    rows = [r for r in everything if first <= r.month <= last]
    subscriptions: dict[str, ChargeLine] = {}
    prices: dict[str, dict[str, list[Decimal]]] = defaultdict(lambda: defaultdict(list))
    fees: dict[str, ChargeLine] = {}

    def add(lines: dict[str, ChargeLine], name: str, row: LedgerRow, spend: Decimal) -> None:
        line = lines.setdefault(name, ChargeLine(name))
        line.year += spend
        line.month += spend if row.month == last else ZERO
        line.ids.append(row.id)
        line.account = row.account_label

    for r in sorted(rows, key=lambda r: (r.txn.txn_date, r.id)):
        if found := fee_of(r):
            add(fees, found.name, r, -r.txn.amount)
            continue
        if r.kind not in SPEND_KINDS:
            continue
        for category, amount in r.parts:
            if category == SUBSCRIPTIONS:
                spend = spending_amount(r.kind, amount)
                add(subscriptions, r.merchant, r, spend)
                prices[r.merchant][r.month].append(spend)
    for name, line in subscriptions.items():
        now = prices[name].get(last, [])
        for m in sorted(prices[name], reverse=True):
            then = prices[name][m]
            if len(now) != 1 or len(then) != 1:  # several plans in a month are not one price
                break
            if then != now:
                line.was, line.was_until = then[0], m
                break

    by_id = {r.id: r for r in everything}
    unlabelled = []
    for s in recurring(repo, account):
        latest = by_id[s.ids[-1]]
        if latest.month == last and latest.txn.category == UNCATEGORISED:
            ids = [i for i in s.ids if by_id[i].month >= first]
            paid = sum((-by_id[i].txn.amount for i in ids), ZERO)
            unlabelled.append(
                ChargeLine(s.merchant, s.latest, paid, ids, account=latest.account_label)
            )

    def ranked(lines: list[ChargeLine]) -> list[ChargeLine]:
        return sorted(lines, key=lambda x: (-x.year, x.name))

    hidden = {f.name for f in FEE_TYPES if f.hidden}
    return Charges(
        first,
        ranked(list(subscriptions.values())),
        unlabelled,  # already biggest first
        ranked([x for x in fees.values() if x.name not in hidden]),
        ranked([x for x in fees.values() if x.name in hidden]),
    )


# --- editing -------------------------------------------------------------------------


def _row(repo: Repo, txn_id: int) -> LedgerRow:
    for r in ledger_rows(repo):
        if r.id == txn_id:
            return r
    raise NoSuchTransaction(txn_id)


def similar_rows(repo: Repo, txn_id: int, category: str) -> list[LedgerRow]:
    """Other rows from the same merchant that would change if this one became `category`."""
    target = _row(repo, txn_id)
    if target.merchant in NO_NAME:
        return []
    return [
        r
        for r in ledger_rows(repo)
        if r.id != txn_id and r.merchant == target.merchant and r.txn.category != category
    ]


def set_category(repo: Repo, txn_id: int, category: str, *, similar: bool) -> int:
    """Recategorise one row and, when asked, its look-alikes plus future imports."""
    target = _row(repo, txn_id)
    others = similar_rows(repo, txn_id, category) if similar else []
    with repo.atomic():
        for r in [target, *others]:
            repo.set_category(r.id, category)
        repo.set_splits(txn_id, [])
        if similar and target.merchant not in NO_NAME:
            repo.add_rule(target.merchant, category)
    return 1 + len(others)


@dataclass(slots=True)
class Unlabelled:
    """Spending without a category that has one name, or a single row that has no name."""

    name: str
    amount: Decimal = ZERO
    rows: list[LedgerRow] = field(default_factory=list)


def to_label(repo: Repo) -> list[Unlabelled]:
    """What needs a category, biggest total first. A split is left out: the user made it."""
    groups: dict[str | int, Unlabelled] = {}
    for r in ledger_rows(repo):
        if r.kind not in (Kind.SPENDING, Kind.REFUND) or len(r.parts) > 1:
            continue
        if r.txn.category != UNCATEGORISED:
            continue
        key = r.id if r.merchant in NO_NAME else r.merchant
        group = groups.setdefault(key, Unlabelled(r.merchant))
        group.amount += spending_amount(r.kind, r.txn.amount)
        group.rows.append(r)
    return sorted(groups.values(), key=lambda g: -abs(g.amount))


def label_group(repo: Repo, ids: set[int], category: str) -> tuple[list[int], dict[str, str]]:
    """Label these rows, and their names in future imports. Rows with a category are not touched.

    Returns what `undo_label` needs: the rows changed, and any rules that were replaced.
    """
    if category == UNCATEGORISED:
        raise ValueError("choose a category")
    rows = [r for g in to_label(repo) for r in g.rows if r.id in ids]
    names = {r.merchant for r in rows} - NO_NAME
    replaced = {name: c for name, c in repo.user_rules() if name in names}
    with repo.atomic():
        for r in rows:
            repo.set_category(r.id, category)
        for name in names:
            repo.add_rule(name, category)
    return [r.id for r in rows], replaced


def undo_label(repo: Repo, ids: set[int], category: str, replaced: dict[str, str]) -> int:
    """Put back what `label_group` changed. A row given another category since then is kept."""
    rows = [r for r in ledger_rows(repo) if r.id in ids and r.txn.category == category]
    rules_now = dict(repo.user_rules())
    with repo.atomic():
        for r in rows:
            repo.set_category(r.id, UNCATEGORISED)
        for name in {r.merchant for r in rows}:
            if rules_now.get(name) == category:
                repo.delete_rule(name)
                if name in replaced:
                    repo.add_rule(name, replaced[name])
    return len(rows)


def set_note(repo: Repo, txn_id: int, note: str) -> None:
    _row(repo, txn_id)
    with repo.atomic():
        repo.set_note(txn_id, note[:500])


def split(repo: Repo, txn_id: int, parts: list[tuple[str, Decimal]]) -> None:
    """Share one transaction between categories. Parts are positive and must add up exactly."""
    row = _row(repo, txn_id)
    total = abs(row.txn.amount)
    if parts and (len(parts) < 2 or any(a <= 0 for _, a in parts)):
        raise ValueError("a split needs two or more positive amounts")
    if parts and sum((a for _, a in parts), ZERO) != total:
        raise ValueError(f"the parts must add up to exactly {total}")
    sign = -1 if row.txn.amount < 0 else 1
    with repo.atomic():
        repo.set_splits(txn_id, [(c, sign * a) for c, a in parts])


# --- resetting a month ---------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class MonthReset:
    """What a reset removes, and the statements to import again to get it back."""

    rows: list[LedgerRow]
    by_hand: int  # rows with a note, a split or a label that an import does not bring back
    statements: list[StoredStatement]
    emptied: list[Account]  # accounts with nothing else in them


def month_reset(repo: Repo, year: int, month: int) -> MonthReset:
    """Works out a reset without changing anything.

    A statement can hold a few purchases dated outside its own period. When it has to be imported
    again, those go too, because the import would add them a second time.
    """
    target, when = month_period(year, month), f"{year}-{month:02d}"
    source = repo.statement_of()
    stored = {s.id: s for s in repo.statements()}
    ledger = ledger_rows(repo)
    touched = {s.id for s in stored.values() if s.period.intersect(target)}
    touched |= {source[r.id] for r in ledger if r.month == when}

    def goes(r: LedgerRow) -> bool:
        own = stored[source[r.id]]
        inside = own.period.start <= r.txn.txn_date <= own.period.end
        return r.month == when or (own.id in touched and not inside)

    rows = [r for r in ledger if goes(r)]
    own_rules = _category_rules(repo)
    by_hand = [
        r
        for r in rows
        if r.txn.note
        or len(r.parts) > 1
        or r.txn.category != categorise(r.txn.description, own_rules)
    ]
    left = {s.account_id for s in stored.values() if without(s.period, target)}
    return MonthReset(
        rows,
        len(by_hand),
        [s for s in stored.values() if s.id in touched],
        [a for a in repo.accounts() if a.id not in left],
    )


def reset_month(repo: Repo, year: int, month: int) -> MonthReset:
    """Remove one month. The other days of its statements stay as they are."""
    plan = month_reset(repo, year, month)
    with repo.atomic():
        repo.delete_transactions([r.id for r in plan.rows])
        for s in plan.statements:
            repo.cut_statement(s.id, without(s.period, month_period(year, month)))
        for a in plan.emptied:
            repo.delete_account(a.id)
    return plan
