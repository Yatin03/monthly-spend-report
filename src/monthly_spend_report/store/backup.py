"""Backup and restore: everything in one file, encrypted with a password the user chooses.

The database key stays in this Mac's Keychain, so a copy of the database alone is no use on
another Mac. A backup has its own password, which is never stored or logged.
"""

from __future__ import annotations

import tempfile
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import sqlcipher3

from monthly_spend_report.parsers import MAX_BYTES
from monthly_spend_report.store.repo import Repo

# Parents first, so every row finds the one it points to.
TABLES = (
    "accounts",
    "statements",
    "transactions",
    "splits",
    "column_mappings",
    "category_rules",
)


class BackupError(ValueError):
    """The backup cannot be made or restored. The message says why, without any content."""


class _OnlyLooking(Exception):
    """Undoes a restore that was only a check."""


@dataclass(frozen=True, slots=True)
class Contents:
    transactions: int
    accounts: int
    start: date | None
    end: date | None


def contents(repo: Repo) -> Contents:
    """Counts and dates. Reading every row also proves that each one can be used."""
    ledger, statements = repo.ledger(), repo.statements()
    split = [amount for parts in repo.splits().values() for _, amount in parts]
    if not all(a.is_finite() for a in [*(t.amount for t in ledger), *split]):
        raise ValueError("not an amount")
    for (signature,) in repo.conn.execute("SELECT signature FROM column_mappings").fetchall():
        repo.get_mapping(signature)
    return Contents(
        len(ledger),
        len(repo.accounts()),
        min((s.period.start for s in statements), default=None),
        max((s.period.end for s in statements), default=None),
    )


def make_backup(repo: Repo, password: str) -> bytes:
    with tempfile.TemporaryDirectory() as folder:  # only encrypted pages are written here
        path = Path(folder) / "backup"
        with _attached(repo, path, password):
            repo.conn.execute("SELECT sqlcipher_export('backup')").fetchall()
            repo.conn.commit()
        data = path.read_bytes()
    # ponytail: about 50,000 transactions. Raise the upload limit too if anyone gets there.
    if len(data) > MAX_BYTES:
        raise BackupError("There is too much data for one backup file.")
    return data


def restore(repo: Repo, data: bytes, password: str, *, keep: bool) -> Contents:
    """Replace everything with the backup, or change nothing at all.

    Without `keep` it does the same work and then undoes it, so a check finds every problem
    that the real restore would.
    """
    found: Contents | None = None
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "backup"
        path.write_bytes(data)
        try:
            with _attached(repo, path, password):
                columns = _columns(repo)
                with suppress(_OnlyLooking), repo.atomic():
                    for table in reversed(TABLES):
                        repo.conn.execute(f"DELETE FROM main.{table}")  # noqa: S608 - fixed names
                    for table in TABLES:
                        names = ", ".join(columns[table])
                        repo.conn.execute(
                            f"INSERT INTO main.{table}({names}) "  # noqa: S608 - our own names
                            f"SELECT {names} FROM backup.{table}"
                        )
                    found = contents(repo)
                    if not keep:
                        raise _OnlyLooking
        except (sqlcipher3.Error, ValueError, ArithmeticError, TypeError, AttributeError) as exc:
            if isinstance(exc, BackupError):
                raise
            raise BackupError("This backup is damaged, so nothing was changed.") from None
    assert found is not None
    return found


@contextmanager
def _attached(repo: Repo, path: Path, password: str) -> Iterator[None]:
    try:
        repo.conn.execute("ATTACH DATABASE ? AS backup KEY ?", (str(path), password))
    except sqlcipher3.Error:
        raise BackupError(
            "This password does not open the file. If you are sure of the password, the file is "
            "damaged or is not a backup."
        ) from None
    try:
        yield
    finally:
        repo.conn.execute("DETACH DATABASE backup")


def _columns(repo: Repo) -> dict[str, list[str]]:
    """Our own column names, once the backup is known to hold the same plain tables."""
    rows = repo.conn.execute("SELECT type, name, sql FROM backup.sqlite_master").fetchall()
    plain = ("CREATE TABLE ", "CREATE INDEX ")
    if {r[1] for r in rows if r[0] == "table"} != set(TABLES):
        raise BackupError("This is not a Monthly Spend Report backup.")
    if any(r[2] is not None and not str(r[2]).startswith(plain) for r in rows):
        raise BackupError("This is not a Monthly Spend Report backup.")

    def of(schema: str, table: str) -> list[tuple[str, str, int]]:
        found = repo.conn.execute(f"PRAGMA {schema}.table_xinfo({table})").fetchall()
        return sorted((r[1], r[2], r[6]) for r in found)

    if any(of("main", t) != of("backup", t) for t in TABLES):
        raise BackupError("This backup was made by a different version of the app.")
    return {t: [name for name, _, _ in of("main", t)] for t in TABLES}
