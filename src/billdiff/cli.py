"""Command line: billdiff, billdiff import, billdiff anonymise, billdiff --demo."""

from __future__ import annotations

import secrets
import signal
import socket
import sys
import tempfile
import threading
import webbrowser
from datetime import date
from pathlib import Path
from typing import Annotated

import typer
import uvicorn

from billdiff import service
from billdiff.anonymise import AnonymiseError, anonymise_file, anonymise_pdf, pdf_text
from billdiff.core.money import MoneyError, format_inr, parse_amount
from billdiff.core.types import AccountKind, Period
from billdiff.demo import load_demo
from billdiff.parsers import MAX_BYTES, UnsupportedFile, is_pdf
from billdiff.parsers.pdf import PasswordNeeded
from billdiff.parsers.table import TableError
from billdiff.store.db import WrongKeyError, get_or_create_key, open_db
from billdiff.store.repo import Repo
from billdiff.web.app import create_app

app = typer.Typer(add_completion=False, pretty_exceptions_enable=False)
DATA_DIR = Path.home() / "Library" / "Application Support" / "BillDiff"


def open_ledger() -> Repo:
    DATA_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
    path = DATA_DIR / "ledger.db"
    try:
        repo = Repo(open_db(path, get_or_create_key()))
    except WrongKeyError:
        typer.echo(
            f"The key in your Keychain does not open {path}.\n"
            "Restore the 'billdiff' Keychain item, or move that file away to start again.",
            err=True,
        )
        raise typer.Exit(1) from None
    path.chmod(0o600)
    return repo


@app.callback(invoke_without_command=True)
def main(
    ctx: typer.Context,
    demo: Annotated[bool, typer.Option("--demo", help="Open with fictional data.")] = False,
    port: Annotated[int, typer.Option(help="Local port.")] = 8765,
    browser: Annotated[bool, typer.Option(help="Open the browser.")] = True,
) -> None:
    """See where your money goes, what changed since last month, and why. Runs only on this Mac."""
    if ctx.invoked_subcommand is not None:
        return
    if not demo:
        serve(open_ledger(), port=port, browser=browser, demo=False)
        return
    # A plain kill would skip the clean-up below; turn it into a normal exit.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    with tempfile.TemporaryDirectory(prefix="billdiff-demo-") as folder:
        repo = Repo(open_db(Path(folder) / "demo.db", secrets.token_hex(32)))
        load_demo(repo)
        typer.echo("Demo: everything here is fictional and is deleted when you stop.")
        serve(repo, port=port, browser=browser, demo=True)
        repo.conn.close()


def serve(repo: Repo, *, port: int, browser: bool, demo: bool) -> None:
    with socket.socket() as probe:
        if probe.connect_ex(("127.0.0.1", port)) == 0:
            typer.echo(f"Port {port} is in use. Try: billdiff --port {port + 1}", err=True)
            raise typer.Exit(1)
    url = f"http://127.0.0.1:{port}"
    typer.echo(f"BillDiff is running at {url}. Press Ctrl+C to stop.")
    if browser:
        opener = threading.Timer(1.0, webbrowser.open, [url])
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
    repo = open_ledger()
    for path in files:
        typer.echo(f"\n{path.name}")
        if path.stat().st_size > MAX_BYTES:
            typer.echo("  Skipped: file is larger than 10 MB", err=True)
            continue
        known = repo.accounts()
        for n, a in enumerate(known, start=1):
            typer.echo(f"  {n}. {service.account_name(a)} ({a.kind.value})")
        pick = typer.prompt("  Account number, or 0 for a new one", type=int) if known else 0
        if 1 <= pick <= len(known):
            label, kind, last4 = known[pick - 1].label, known[pick - 1].kind, known[pick - 1].last4
        else:
            label = typer.prompt("  Account name")
            kind = typer.prompt("  bank or card", type=AccountKind)
            last4 = typer.prompt("  Last 4 digits only", value_proc=_last4)
        period = typer.prompt(
            "  Period as 2026-11-01:2026-11-30 (Enter to use the rows' dates)",
            default="",
            show_default=False,
            value_proc=_period,
        )
        totals = _ask_totals() if kind == AccountKind.CARD else None
        try:
            review = service.review_import(
                repo,
                filename=path.name,
                data=path.read_bytes(),
                account_label=label,
                account_kind=kind,
                last4=last4,
                period=period or None,
                totals=totals,
            )
        except (UnsupportedFile, TableError) as exc:
            typer.echo(f"  Skipped: {exc}", err=True)
            typer.echo("  If the columns are unusual, map them in the dashboard's Import screen.")
            continue
        if review.already_imported:
            typer.echo("  Already imported.")
            continue
        _show(review)
        if typer.confirm("  Save it?"):
            service.save_review(repo, review)
            typer.echo("  Saved. Your original file was not copied.")


def _last4(value: str) -> str:
    if len(value) != 4 or not value.isascii() or not value.isdigit():
        raise typer.BadParameter("give exactly four digits")
    return value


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
        typer.echo(f"    {t.txn_date}  {money:>16}  {t.description[:60]}")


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
