"""JSON API and static UI. Thin: every rule lives in service.py and core/.

Handlers are async and never await while using the database, so one connection is enough.
Money always travels as a string, never as a float.
"""

from __future__ import annotations

import json
import logging
import secrets
import time
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Any

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, StringConstraints

from monthly_spend_report import service
from monthly_spend_report.core.categorise import DEFAULT_RULES, NO_NAME, PEOPLE, UNCATEGORISED
from monthly_spend_report.core.classify import SPEND_KINDS, spending_amount
from monthly_spend_report.core.compare import Waterfall
from monthly_spend_report.core.money import MoneyError, parse_amount
from monthly_spend_report.core.types import AccountKind, Period, hide_numbers
from monthly_spend_report.export import transactions_csv
from monthly_spend_report.parsers import MAX_BYTES, KindNeeded, UnsupportedFile, is_pdf, read_rows
from monthly_spend_report.parsers.pdf import PasswordNeeded
from monthly_spend_report.parsers.table import ROLES, TableError
from monthly_spend_report.store.backup import BackupError, Contents, contents, make_backup, restore
from monthly_spend_report.store.repo import Repo
from monthly_spend_report.web.security import LocalOnlyMiddleware

# Counts only: never file names, descriptions or amounts.
log = logging.getLogger("monthly_spend_report")
STATIC_DIR = Path(__file__).resolve().parent.parent / "static"
REVIEW_TTL_SECONDS = 30 * 60
MAX_PENDING = 100
DELETE_PHRASE = "DELETE ALL DATA"
ZERO = Decimal("0.00")


Category = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]


class CategoryBody(BaseModel):
    category: Category
    similar: bool = False


class LabelBody(BaseModel):
    ids: set[int] = Field(min_length=1, max_length=10_000)
    category: Category


class UndoLabelBody(LabelBody):
    replaced: dict[str, Category] = {}


class NoteBody(BaseModel):
    note: str = Field(max_length=500)


class SplitPart(BaseModel):
    category: str = Field(min_length=1, max_length=60)
    amount: str


class SplitBody(BaseModel):
    parts: list[SplitPart] = Field(max_length=20)


class CommitBody(BaseModel):
    tokens: list[str]


class BackupBody(BaseModel):
    password: str = Field(min_length=8, max_length=200)


class DeleteBody(BaseModel):
    confirm: str


def create_app(
    repo: Repo, *, port: int, static_dir: Path = STATIC_DIR, demo: bool = False
) -> FastAPI:
    app = FastAPI(title="Monthly Spend Report", docs_url=None, redoc_url=None, openapi_url=None)
    pending: dict[str, tuple[float, service.ImportReview]] = {}
    backups: dict[str, bytes] = {}  # the last one made, encrypted, until it is saved

    @app.exception_handler(service.NoSuchTransaction)
    async def not_found(_: Request, __: Exception) -> JSONResponse:
        return JSONResponse({"detail": "no such transaction"}, 404)

    def known(account: str) -> None:
        """A name that matches nothing would show zeros, which look like real figures."""
        if account and account not in {service.account_name(a) for a in repo.accounts()}:
            raise HTTPException(404, "no such account")

    # --- reading ---------------------------------------------------------------------
    @app.get("/api/meta")
    async def meta() -> dict[str, Any]:
        months = service.months(repo)
        complete = [m for m in months if service.coverage(repo, *_month(m)).complete]
        names = {r.category for r in DEFAULT_RULES} | {c for _, c in repo.user_rules()}
        names |= {r.txn.category for r in service.ledger_rows(repo)} | {PEOPLE, UNCATEGORISED}
        accounts = {a.id: service.account_name(a) for a in repo.accounts()}
        own_complete = {
            name: [m for m in months if service.coverage(repo, *_month(m), name).complete]
            for name in accounts.values()
        }
        return {
            "demo": demo,
            "months": months,
            "complete_months": complete,
            "categories": sorted(names),
            "accounts": [
                {"name": name, "kind": a.kind, "complete_months": own_complete[name]}
                for a in repo.accounts()
                for name in [accounts[a.id]]
            ],
            "statements": [
                {
                    "id": s.id,
                    "account": accounts[s.account_id],
                    "start": s.period.start.isoformat(),
                    "end": s.period.end.isoformat(),
                    "verified": s.reconciliation.verified,
                }
                for s in repo.statements()
            ],
        }

    @app.get("/api/overview")
    async def overview(month: str, account: str = "") -> dict[str, Any]:
        known(account)
        year, number = _month(month)
        s = service.month_summary(repo, year, number, account)
        cov = service.coverage(repo, year, number, account)
        before = (year, number - 1) if number > 1 else (year - 1, 12)
        previous = None
        if cov.complete and service.coverage(repo, *before, account).complete:
            p = service.month_summary(repo, *before, account)
            name = f"{before[0]}-{before[1]:02d}"
            previous = {"month": name, "income": str(p.income), "spending": str(p.spending)}
        return {
            "previous": previous,
            "income": str(s.income),
            "spending": str(s.spending),
            "people": str(s.people),
            "fees": str(s.fees),
            "net": str(s.net),
            "other_credits": str(s.other_credits),
            "foreign": {code: str(v) for code, v in s.foreign.items()},
            "complete": cov.complete,
            "missing_accounts": cov.missing_accounts,
            "dues": [
                {
                    "account": d.account,
                    "since": d.period.start.isoformat(),
                    "total_due": str(d.total_due),
                    "remaining": str(d.remaining),
                    "due_date": d.due_date.isoformat() if d.due_date else None,
                    "verified": d.verified,
                    "gap": None if d.gap is None else str(d.gap),
                }
                for d in service.card_dues(repo)
                if account in ("", d.account)
            ],
        }

    @app.get("/api/changes")
    async def changes(month: str, against: str = "", account: str = "") -> dict[str, Any]:
        known(account)
        cur = _month(month)
        prev = (cur[0], cur[1] - 1) if cur[1] > 1 else (cur[0] - 1, 12)
        if against:
            prev = _month(against)
        if prev == cur:
            raise HTTPException(400, "choose two different months")
        previous = f"{prev[0]}-{prev[1]:02d}"
        wf = service.changes(repo, prev, cur, account)
        if wf is None:
            missing = {
                name: service.coverage(repo, *m, account).missing_accounts
                for name, m in ((previous, prev), (month, cur))
            }
            return {"available": False, "previous": previous, "missing": missing}
        return _waterfall(wf)

    @app.get("/api/changes/statements")
    async def statement_changes(current: int, previous: int) -> dict[str, Any]:
        try:
            return _waterfall(service.statement_changes(repo, previous, current))
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.get("/api/spending")
    async def spending(month: str, account: str = "") -> dict[str, Any]:
        known(account)
        _month(month)
        totals: dict[str, dict[str, Decimal]] = {
            "category": {},
            "merchant": {},
            "account": {},
            "month": {m: Decimal("0.00") for m in service.months(repo)},
        }

        def add(group: str, key: str, value: Decimal) -> None:
            totals[group][key] = totals[group].get(key, Decimal("0.00")) + value

        for r in service.ledger_rows(repo, account):
            if r.kind not in SPEND_KINDS:
                continue
            for category, amount in r.parts:
                if category == PEOPLE:
                    continue
                value = spending_amount(r.kind, amount)
                add("month", r.month, value)
                if r.month == month:
                    add("category", category, value)
                    add("merchant", r.merchant, value)
                    add("account", r.account_label, value)
        out: dict[str, Any] = {}
        for group, values in totals.items():
            items = list(values.items())
            if group != "month":
                items.sort(key=lambda kv: kv[1], reverse=True)
            out[group] = [{"name": k, "amount": str(v)} for k, v in items if v or group == "month"]
        return out

    @app.get("/api/flows")
    async def flows(month: str, account: str = "") -> dict[str, Any]:
        known(account)
        found = service.flows(repo, *_month(month), account)
        return {
            name: [
                {"source": f.source, "target": f.target, "amount": str(f.amount), "query": f.query}
                for f in links
            ]
            for name, links in found.items()
        }

    @app.get("/api/transactions")
    async def transactions(
        q: str = "",
        month: str = "",
        category: str = "",
        merchant: str = "",
        account: str = "",
        kind: str = "",
        spend: bool = False,
        ids: str = "",
        since: str = "",
        statement: str = "",
    ) -> dict[str, Any]:
        months, kinds = _list(month), _list(kind)
        wanted = {int(i) for i in _list(ids) if i.isdigit()}
        statements = [s for s in repo.statements() if str(s.id) in _list(statement)]
        rows, total = [], Decimal("0.00")
        accounts: dict[str, Decimal] = {}
        for r in service.ledger_rows(repo):
            if (
                (months and r.month not in months)
                or (kinds and r.kind not in kinds)
                or (merchant and r.merchant != merchant)
                or (account and r.account_label != account)
                or (wanted and r.id not in wanted)
                or (since and r.txn.txn_date.isoformat() < since)
                or (statement and not any(service.in_statement(r, s) for s in statements))
                or (
                    q
                    and q.upper()
                    not in f"{hide_numbers(r.txn.description)} {r.txn.note} {r.txn.amount}".upper()
                )
                or (spend and r.kind not in SPEND_KINDS)
            ):
                continue
            parts = [p for p in r.parts if not category or p[0] == category]
            if spend and not category:
                parts = [p for p in parts if p[0] != PEOPLE]
            if not parts:
                continue
            for _, amount in parts:
                if r.txn.currency == "INR":
                    value = spending_amount(r.kind, amount) if spend else amount
                    total += value
                    accounts[r.account_label] = accounts.get(r.account_label, ZERO) + value
            rows.append(_txn(r))
        rows.sort(key=lambda x: (x["date"], x["id"]), reverse=True)
        ranked = sorted(accounts.items(), key=lambda kv: -abs(kv[1]))
        return {
            "total": str(total),
            "accounts": [{"name": name, "amount": str(v)} for name, v in ranked],
            "rows": rows,
        }

    @app.get("/api/recurring")
    async def recurring() -> list[dict[str, Any]]:
        paid_with = {r.id: r.account_label for r in service.ledger_rows(repo)}
        return [
            {
                "merchant": s.merchant,
                "emi": s.merchant.startswith("EMI"),
                "months": s.months,
                "first": str(s.first),
                "latest": str(s.latest),
                "rise": str(s.latest - s.first),
                "last_seen": s.last_seen.isoformat(),
                "account": paid_with[s.ids[-1]],
                "ids": s.ids,
            }
            for s in service.recurring(repo)
        ]

    @app.get("/api/charges")
    async def charges(month: str, account: str = "") -> dict[str, Any]:
        known(account)
        found = service.charges(repo, *_month(month), account)

        def lines(items: list[service.ChargeLine]) -> dict[str, Any]:
            return {
                "month": str(sum((x.month for x in items), ZERO)),
                "year": str(sum((x.year for x in items), ZERO)),
                "ids": [i for x in items for i in x.ids],
                "items": [
                    {
                        "name": x.name,
                        "month": str(x.month),
                        "year": str(x.year),
                        "ids": x.ids,
                        "account": x.account,
                        "was": None if x.was is None else str(x.was),
                        "was_until": x.was_until,
                    }
                    for x in items
                ],
            }

        return {
            "first_month": max(found.first_month, *service.months(repo)[:1], ""),
            "subscriptions": lines(found.subscriptions),
            "unlabelled": lines(found.unlabelled),
            "fees": lines(found.fees),
            "hidden": lines(found.hidden),
        }

    @app.get("/api/fees")
    async def fees() -> dict[str, Any]:
        groups: dict[str, dict[str, Any]] = {}
        total = ZERO
        for r in service.ledger_rows(repo):
            fee = service.fee_of(r)
            if fee is None:
                continue
            group = groups.setdefault(
                fee.name, {"name": fee.name, "hidden": fee.hidden, "amount": ZERO, "ids": []}
            )
            group["amount"] -= r.txn.amount
            group["ids"].append(r.id)
            total -= r.txn.amount
        ranked = sorted(groups.values(), key=lambda g: g["amount"], reverse=True)
        return {"total": str(total), "groups": [{**g, "amount": str(g["amount"])} for g in ranked]}

    @app.get("/api/checks")
    async def checks() -> dict[str, Any]:
        found: dict[str, Any] = {k: [_txn(r) for r in v] for k, v in service.checks(repo).items()}
        return {**found, "not_verified": service.unverified(repo)}

    @app.get("/api/accounts")
    async def accounts() -> dict[str, Any]:
        return {"months": service.months(repo), "accounts": service.account_coverage(repo)}

    @app.get("/api/export.csv")
    async def export_csv() -> Response:
        rows = [_txn(r) for r in service.ledger_rows(repo)]
        return Response(
            transactions_csv(rows),
            media_type="text/csv; charset=utf-8",
            headers={
                "Content-Disposition": 'attachment; filename="monthly-spend-report.export.csv"'
            },
        )

    # --- editing ---------------------------------------------------------------------
    @app.get("/api/transactions/{txn_id}/similar")
    async def similar(txn_id: int, category: str) -> dict[str, int]:
        return {"count": len(service.similar_rows(repo, txn_id, category))}

    @app.post("/api/transactions/{txn_id}/category")
    async def set_category(txn_id: int, body: CategoryBody) -> dict[str, int]:
        changed = service.set_category(repo, txn_id, body.category, similar=body.similar)
        return {"changed": changed}

    @app.get("/api/label")
    async def to_label() -> list[dict[str, Any]]:
        return [
            {
                "name": g.name,
                "named": g.name not in NO_NAME,
                "amount": str(g.amount),
                "ids": [r.id for r in g.rows],
                "accounts": sorted({r.account_label for r in g.rows}),
                "last": g.rows[-1].txn.txn_date.isoformat(),
                "description": hide_numbers(g.rows[-1].txn.description),
            }
            for g in service.to_label(repo)
        ]

    @app.post("/api/label")
    async def label(body: LabelBody) -> dict[str, Any]:
        try:
            ids, replaced = service.label_group(repo, body.ids, body.category)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        return {"ids": ids, "category": body.category, "replaced": replaced}

    @app.post("/api/label/undo")
    async def undo_label(body: UndoLabelBody) -> dict[str, int]:
        return {"changed": service.undo_label(repo, body.ids, body.category, body.replaced)}

    @app.post("/api/transactions/{txn_id}/note")
    async def set_note(txn_id: int, body: NoteBody) -> dict[str, bool]:
        service.set_note(repo, txn_id, body.note)
        return {"ok": True}

    @app.post("/api/transactions/{txn_id}/split")
    async def split(txn_id: int, body: SplitBody) -> dict[str, bool]:
        try:
            parts = [(p.category.strip(), parse_amount(p.amount)) for p in body.parts]
            service.split(repo, txn_id, parts)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        return {"ok": True}

    @app.get("/api/rules")
    async def list_rules() -> list[dict[str, str]]:
        return [{"pattern": p, "category": c} for p, c in repo.user_rules()]

    @app.post("/api/rules/delete")
    async def delete_rule(body: dict[str, str]) -> dict[str, bool]:
        with repo.atomic():
            repo.delete_rule(body.get("pattern", ""))
        return {"ok": True}

    def reset_plan(found: service.MonthReset) -> dict[str, Any]:
        names = {a.id: service.account_name(a) for a in repo.accounts()}
        names |= {a.id: service.account_name(a) for a in found.emptied}
        return {
            "transactions": len(found.rows),
            "by_hand": found.by_hand,
            "statements": [
                {
                    "account": names[s.account_id],
                    "start": s.period.start.isoformat(),
                    "end": s.period.end.isoformat(),
                }
                for s in found.statements
            ],
            "emptied": [names[a.id] for a in found.emptied],
        }

    @app.get("/api/months/{month}/reset")
    async def month_reset(month: str) -> dict[str, Any]:
        return reset_plan(service.month_reset(repo, *_month(month)))

    @app.post("/api/months/{month}/reset")
    async def reset_month(month: str) -> dict[str, Any]:
        done = service.reset_month(repo, *_month(month))
        log.info("one month reset")
        return reset_plan(done)

    @app.post("/api/data/delete")
    async def delete_data(body: DeleteBody) -> dict[str, bool]:
        if body.confirm != DELETE_PHRASE:
            raise HTTPException(400, f"type {DELETE_PHRASE} to confirm")
        repo.delete_all()
        pending.clear()
        log.info("all data deleted")
        return {"ok": True}

    # --- backup ----------------------------------------------------------------------
    @app.post("/api/backup")
    async def backup(body: BackupBody) -> dict[str, str]:
        try:
            data = make_backup(repo, body.password)
        except BackupError as exc:
            raise HTTPException(400, str(exc)) from exc
        backups.clear()
        token = secrets.token_urlsafe(16)
        backups[token] = data
        log.info("backup made")
        return {"token": token}

    @app.get("/api/backup/{token}")
    async def backup_file(token: str) -> Response:
        if token not in backups:
            raise HTTPException(404, "make the backup again")
        name = f"monthly-spend-report-{date.today().isoformat()}.backup"
        return Response(
            backups[token],
            media_type="application/octet-stream",
            headers={"Content-Disposition": f'attachment; filename="{name}"'},
        )

    @app.post("/api/restore")
    async def restore_backup(
        file: UploadFile = File(...),  # noqa: B008
        password: str = Form(..., max_length=200),
        replace: bool = Form(False),
    ) -> dict[str, Any]:
        """Without `replace` this only checks the file and says what is in it."""
        now = contents(repo)
        try:
            found = restore(repo, await file.read(MAX_BYTES + 1), password, keep=replace)
        except BackupError as exc:
            raise HTTPException(400, str(exc)) from exc
        if replace:
            pending.clear()
            log.info("backup restored")
        return {"backup": _contents(found), "now": _contents(now)}

    # --- importing -------------------------------------------------------------------
    @app.post("/api/import/review")
    async def import_review(
        file: UploadFile = File(...),  # noqa: B008 - how FastAPI declares an upload
        label: str = Form("", max_length=60),
        kind: AccountKind | None = Form(None),  # noqa: B008
        corrected: bool = Form(False),
        period_start: str = Form(""),
        period_end: str = Form(""),
        previous_due: str = Form(""),
        total_due: str = Form(""),
        due_date: str = Form(""),
        mapping: str = Form(""),
        password: str = Form("", max_length=200),
    ) -> dict[str, Any]:
        """Reads what it can from the file. `corrected` means the dates and dues sent here are
        the user's own, so an empty one stays empty instead of being read from the file."""
        name, data = file.filename or "upload", await file.read(MAX_BYTES + 1)
        try:
            period = (
                Period(date.fromisoformat(period_start), date.fromisoformat(period_end))
                if corrected and period_start and period_end
                else None
            )
            if period and period.start > period.end:
                raise ValueError("the period ends before it starts")
            totals = service.CardTotals(
                parse_amount(previous_due) if previous_due else None,
                parse_amount(total_due) if total_due else None,
                date.fromisoformat(due_date) if due_date else None,
            )
            columns = _mapping(mapping)
        except (MoneyError, ValueError) as exc:
            raise HTTPException(400, str(exc)) from exc
        try:
            review = service.review_import(
                repo,
                filename=name,
                data=data,
                account_label=hide_numbers(label.strip()) if label.strip() else "",
                account_kind=kind,
                mapping=columns,
                period=period,
                totals=totals if corrected else None,
                password=password,
            )
        except PasswordNeeded:
            return {"status": "needs_password", "wrong": bool(password)}
        except KindNeeded as exc:
            return {"status": "needs_kind", "message": str(exc)}
        except UnsupportedFile as exc:
            return {"status": "unsupported", "message": str(exc)}
        except TableError as exc:
            table = _sample(name, data, password)
            if is_pdf(data) and not table:
                return {"status": "unsupported", "message": str(exc)}
            message = hide_numbers(str(exc))
            return {"status": "needs_mapping", "message": message, "table": table}
        now = time.monotonic()
        for token in [t for t, (at, _) in pending.items() if now - at > REVIEW_TTL_SECONDS]:
            del pending[token]
        if len(pending) >= MAX_PENDING:
            raise HTTPException(429, "too many unsaved files; save or cancel some first")
        pending[review.token] = (now, review)
        log.info("statement reviewed: %d rows", len(review.parsed.txns))
        return {"status": "ready", **_review(review), "table": _sample(name, data, password)}

    @app.post("/api/import/commit")
    async def import_commit(body: CommitBody) -> dict[str, int]:
        missing = [t for t in body.tokens if t not in pending]
        if missing:
            raise HTTPException(404, "that review has expired; add the file again")
        saved = 0
        for token in body.tokens:
            saved += service.save_review(repo, pending.pop(token)[1]) is not None
        log.info("statements saved: %d", saved)
        return {"saved": saved, "skipped": len(body.tokens) - saved}

    @app.post("/api/import/cancel")
    async def import_cancel(body: CommitBody) -> dict[str, bool]:
        for token in body.tokens:
            pending.pop(token, None)
        return {"ok": True}

    # --- UI ----------------------------------------------------------------------------
    @app.get("/api/{rest:path}")
    async def unknown_api(rest: str) -> None:
        raise HTTPException(404, "no such API route")

    if (static_dir / "index.html").is_file():
        app.mount("/", StaticFiles(directory=static_dir, html=True), name="ui")
    else:

        @app.get("/")
        async def not_built() -> FileResponse:
            raise HTTPException(503, "the UI is not built; run: npm --prefix frontend run build")

    app.add_middleware(LocalOnlyMiddleware, port=port, max_body=MAX_BYTES + 64 * 1024)
    return app


def _waterfall(wf: Waterfall) -> dict[str, Any]:
    return {
        "available": True,
        "from_total": str(wf.prev_total),
        "to_total": str(wf.cur_total),
        "difference": str(wf.difference),
        "steps": [
            {
                "category": s.category,
                "delta": str(s.delta),
                "merchants": [
                    {"merchant": m, "delta": str(d)}
                    for m, d in sorted(s.merchants.items(), key=lambda kv: -abs(kv[1]))
                ],
            }
            for s in wf.steps
        ],
    }


def _month(text: str) -> tuple[int, int]:
    try:
        d = date.fromisoformat(f"{text}-01")
    except ValueError as exc:
        raise HTTPException(400, "month must look like 2026-11") from exc
    return d.year, d.month


def _list(text: str) -> list[str]:
    return [part for part in text.split(",") if part]


def _mapping(text: str) -> dict[str, str] | None:
    if not text:
        return None
    raw = json.loads(text)
    allowed = {*ROLES, "positive_means"}
    if not isinstance(raw, dict) or not set(raw) <= allowed:
        raise ValueError("the column mapping is not valid")
    return {str(k): str(v) for k, v in raw.items() if v}


def _sample(name: str, data: bytes, password: str) -> list[list[str]]:
    try:
        rows = [r for r in read_rows(name, data, password)[:40] if any(c.strip() for c in r)]
        return [[hide_numbers(c) for c in row] for row in rows[:15]]
    except (UnsupportedFile, TableError):
        return []


def _txn(r: service.LedgerRow) -> dict[str, Any]:
    return {
        "id": r.id,
        "date": r.txn.txn_date.isoformat(),
        "account": r.account_label,
        "description": hide_numbers(r.txn.description),
        "amount": str(r.txn.amount),
        "currency": r.txn.currency,
        "category": r.txn.category,
        "merchant": r.merchant,
        "kind": r.kind.value,
        "note": r.txn.note,
        "splits": [{"category": c, "amount": str(abs(a))} for c, a in r.parts]
        if len(r.parts) > 1
        else [],
    }


def _contents(c: Contents) -> dict[str, Any]:
    return {
        "transactions": c.transactions,
        "accounts": c.accounts,
        "start": _text(c.start),
        "end": _text(c.end),
    }


def _text(value: Decimal | date | None) -> str:
    return "" if value is None else str(value)


def _review(review: service.ImportReview) -> dict[str, Any]:
    rec, parsed = review.reconciliation, review.parsed
    return {
        "token": review.token,
        "account": parsed.account_label,
        "kind": parsed.kind,
        "new_account": review.new_account,
        "previous_due": _text(review.totals.previous_due),
        "total_due": _text(review.totals.total_due),
        "due_date": _text(review.totals.due_date),
        "period": {"start": parsed.period.start.isoformat(), "end": parsed.period.end.isoformat()},
        "rows": len(parsed.txns),
        "new_rows": len(review.new_rows),
        "duplicate_rows": review.duplicate_rows,
        "already_imported": review.already_imported,
        "verified": rec.verified,
        "expected": str(rec.expected),
        "stated": None if rec.stated is None else str(rec.stated),
        "gap": None if rec.gap is None else str(rec.gap),
        "reason": rec.reason,
        "transfers": len(review.transfer_pairs),
        "mapping": parsed.mapping,
        "headers": parsed.headers,
        "warnings": review.warnings,
        "preview": [
            {
                "date": t.txn_date.isoformat(),
                "description": hide_numbers(t.description),
                "amount": str(t.amount),
                "currency": t.currency,
            }
            for t in parsed.txns[:200]
        ],
    }
