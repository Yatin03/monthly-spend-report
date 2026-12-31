"""Command line: spendreport, spendreport import, spendreport anonymise, spendreport --demo."""

from __future__ import annotations

import secrets
import socket
import threading
import webbrowser
from datetime import date
from pathlib import Path
from typing import Annotated

import typer
import uvicorn

from monthly_spend_report import service
from monthly_spend_report.anonymise import AnonymiseError, anonymise_file, anonymise_pdf, pdf_text
from monthly_spend_report.core.money import MoneyError, format_inr, parse_amount
from monthly_spend_report.core.types import AccountKind, Period, hide_numbers
from monthly_spend_report.demo import load_demo
from monthly_spend_report.ledger import LedgerError, open_ledger
from monthly_spend_report.parsers import MAX_BYTES, KindNeeded, UnsupportedFile, is_pdf
from monthly_spend_report.parsers.pdf import PasswordNeeded
from monthly_spend_report.parsers.table import TableError
from monthly_spend_report.store.db import open_db
from monthly_spend_report.store.repo import Repo
from monthly_spend_report.web.app import create_app

app = typer.Typer(add_completion=False, pretty_exceptions_enable=False)
PORT = 47831  # an unusual number: 8765 was already another local app's address


def _ledger() -> Repo:
    try:
        return open_ledger()
    except LedgerError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from None


@app.callback(invoke_without_command=True)
def main(
    ctx: typer.Context,
    demo: Annotated[bool, typer.Option("--demo", help="Open with fictional data.")] = False,
    port: Annotated[int, typer.Option(help="Local port.")] = PORT,
    browser: Annotated[bool, typer.Option(help="Open the browser.")] = True,
) -> None:
    """See where your money goes, what changed since last month, and why. Runs only on this Mac."""
    if ctx.invoked_subcommand is not None:
        return
    if not demo:
        serve(_ledger(), port=port, browser=browser, demo=False)
        return
    repo = Repo(open_db(":memory:", secrets.token_hex(32)))  # never touches the disk
    load_demo(repo)
    typer.echo("Demo: everything here is fictional and is gone when you stop.")
    serve(repo, port=port, browser=browser, demo=True)


def serve(repo: Repo, *, port: int, browser: bool, demo: bool) -> None:
    with socket.socket() as probe:
        if probe.connect_ex(("127.0.0.1", port)) == 0:
            typer.echo(f"Port {port} is in use. Try: spendreport --port {port + 1}", err=True)
            raise typer.Exit(1)
    url = f"http://127.0.0.1:{port}"
    typer.echo(f"Monthly Spend Report is running at {url}. Press Ctrl+C to stop.")
    if browser:
        # A new address each time, so the browser cannot show a page it saved from another app.
        opener = threading.Timer(1.0, webbrowser.open, [f"{url}/?{secrets.token_hex(4)}"])
        opener.daemon = True
        opener.start()
    uvicorn.run(
        create_app(repo, port=port, demo=demo),
        host="127.0.0.1",
        port=port,
        log_level="warning",
        access_log=False,
    )


@app.command("import")
def import_files(
    files: Annotated[list[Path], typer.Argument(exists=True, dir_okay=False)],
) -> None:
    """Review statement files one by one, then save the ones you accept."""
    repo = _ledger()
    for path in files:
        typer.echo(f"\n{hide_numbers(path.name)}")
        if path.stat().st_size > MAX_BYTES:
            typer.echo("  Skipped: file is larger than 10 MB", err=True)
            continue
        try:
            review = _review(repo, path)
        except (UnsupportedFile, TableError) as exc:
            typer.echo(f"  Skipped: {exc}", err=True)
            typer.echo("  If the columns are unusual, map them in the dashboard's Import screen.")
            continue
        if review is None:
            typer.echo("  Skipped.")
            continue
        if review.already_imported:
            typer.echo("  Already imported.")
            continue
        _show(review)
        if typer.confirm("  Save it?"):
            service.save_review(repo, review)
            typer.echo("  Saved. Your original file was not copied.")


def _review(repo: Repo, path: Path) -> service.ImportReview | None:
    """Reads what it can from the file, and asks only for what is missing or wrong."""
    data, password, kind = path.read_bytes(), "", None
    label, period, totals = "", None, None
    while True:
        try:
            review = service.review_import(
                repo,
                filename=path.name,
                data=data,
                account_label=label,
                account_kind=kind,
                period=period,
                totals=totals,
                password=password,
            )
        except PasswordNeeded:
            if password:
                typer.echo("  That password does not open this PDF.", err=True)
            password = typer.prompt("  PDF password (Enter to skip)", "", True, show_default=False)
            if not password:
                return None
            continue
        except KindNeeded:
            kind = typer.prompt("  bank or card", type=AccountKind)
            continue
        if review.already_imported or label:
            return review
        parsed = review.parsed
        typer.echo(f"  Account     {parsed.account_label} ({parsed.kind.value})")
        typer.echo(f"  Period      {parsed.period.start} to {parsed.period.end}")
        if typer.confirm("  Is this right?", default=True):
            return review
        for a in repo.accounts():
            typer.echo(f"    {a.label} ({a.kind.value})")
        label = hide_numbers(typer.prompt("  Account name", default=parsed.account_label))
        kind = typer.prompt("  bank or card", type=AccountKind, default=parsed.kind)
        period = (
            typer.prompt(
                "  Period as 2026-11-01:2026-11-30 (Enter to keep it)",
                default="",
                show_default=False,
                value_proc=_period,
            )
            or None
        )
        totals = _ask_totals() if kind == AccountKind.CARD else None


def _period(value: str | Period) -> Period | str:
    if not value or isinstance(value, Period):
        return value
    try:
        start, end = (date.fromisoformat(part.strip()) for part in value.split(":"))
    except ValueError:
        raise typer.BadParameter("use 2026-11-01:2026-11-30") from None
    if start > end:
        raise typer.BadParameter("the period ends before it starts")
    return Period(start, end)


def _ask_totals() -> service.CardTotals:
    def amount(value: str) -> str:
        try:
            return str(parse_amount(value)) if value else ""
        except MoneyError:
            raise typer.BadParameter("not an amount") from None

    def day(value: str) -> str:
        try:
            return date.fromisoformat(value).isoformat() if value else ""
        except ValueError:
            raise typer.BadParameter("use 2026-12-20") from None

    previous = typer.prompt(
        "  Previous due (Enter to skip)", default="", show_default=False, value_proc=amount
    )
    total = typer.prompt(
        "  Total due (Enter to skip)", default="", show_default=False, value_proc=amount
    )
    due = typer.prompt(
        "  Due date as 2026-12-20 (Enter to skip)", default="", show_default=False, value_proc=day
    )
    return service.CardTotals(
        parse_amount(previous) if previous else None,
        parse_amount(total) if total else None,
        date.fromisoformat(due) if due else None,
    )


def _show(review: service.ImportReview) -> None:
    rec, period = review.reconciliation, review.parsed.period
    typer.echo(f"  Period      {period.start} to {period.end}")
    typer.echo(f"  Rows        {len(review.new_rows)} new, {review.duplicate_rows} already saved")
    typer.echo(f"  Transfers   {len(review.transfer_pairs)} matched")
    if rec.verified:
        typer.echo("  Totals      Verified")
    elif rec.gap is not None:
        typer.echo(f"  Totals      Not verified, gap {format_inr(rec.gap)}")
    else:
        typer.echo(f"  Totals      Not verified: {rec.reason}")
    for warning in review.warnings:
        typer.echo(f"  Note        {warning}")
    for t in review.new_rows[:5]:
        money = format_inr(t.amount) if t.currency == "INR" else f"{t.currency} {t.amount}"
        typer.echo(f"    {t.txn_date}  {money:>16}  {hide_numbers(t.description)[:60]}")


@app.command()
def anonymise(
    file: Annotated[Path, typer.Argument(exists=True, dir_okay=False)],
) -> None:
    """Replace every personal value in a statement with fake ones. Shows all of it before saving."""
    data = file.read_bytes()
    try:
        if is_pdf(data):
            fake, ending = _anonymise_locked_pdf(data), "pdf"
            shown = pdf_text(fake)  # read back, so this is what the new file really holds
        else:
            shown, ending = anonymise_file(file.name, data), "csv"
            fake = shown.encode()
    except (AnonymiseError, UnsupportedFile, TableError) as exc:
        typer.echo(f"Cannot anonymise this file: {exc}", err=True)
        raise typer.Exit(1) from None
    typer.echo(shown)
    typer.echo("Check every line above, including the column headings, before you share this.")
    # The original file name can hold a name or account number, so it is not reused.
    target = Path.cwd() / f"statement.anonymised.{ending}"
    if target.exists():
        typer.echo(f"{target} already exists. Move it first.", err=True)
        raise typer.Exit(1)
    if typer.confirm(f"Save to {target}?"):
        target.write_bytes(fake)
        typer.echo("Saved.")


def _anonymise_locked_pdf(data: bytes) -> bytes:
    """Asks for the password only if there is one. It is kept in memory and nowhere else."""
    password = ""
    while True:
        try:
            return anonymise_pdf(data, password)
        except PasswordNeeded:
            if password:
                typer.echo("That password does not open this PDF. Ctrl+C to stop.", err=True)
            password = typer.prompt("PDF password", hide_input=True)


if __name__ == "__main__":
    app()
