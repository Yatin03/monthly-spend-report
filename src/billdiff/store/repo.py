"""Repository: the only place SQL lives. Returns core types, never raw rows."""

from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

import sqlcipher3

from billdiff.core.types import AccountKind, Period, Reconciliation, Txn


@dataclass(frozen=True, slots=True)
class Account:
    id: int
    label: str
    kind: AccountKind
    last4: str


@dataclass(frozen=True, slots=True)
class StoredStatement:
    id: int
    account_id: int
    period: Period
    reconciliation: Reconciliation
    total_due: Decimal | None = None
    due_date: date | None = None


class Repo:
    def __init__(self, conn: sqlcipher3.Connection) -> None:
        self.conn = conn

    # --- accounts ----------------------------------------------------------------
    @contextmanager
    def atomic(self) -> Iterator[None]:
        """All writes inside succeed together or none are kept."""
        try:
            yield
        except BaseException:
            self.conn.rollback()
            raise
        self.conn.commit()

    def ensure_account(self, label: str, kind: AccountKind, last4: str) -> int:
        self.conn.execute(
            "INSERT OR IGNORE INTO accounts(label, kind, last4) VALUES (?, ?, ?)",
            (label, kind.value, last4),
        )
        row = self.conn.execute(
            "SELECT id FROM accounts WHERE kind = ? AND last4 = ?", (kind.value, last4)
        ).fetchone()
        return int(row[0])

    def accounts(self) -> list[Account]:
        rows = self.conn.execute(
            "SELECT id, label, kind, last4 FROM accounts ORDER BY id"
        ).fetchall()
        return [Account(r[0], r[1], AccountKind(r[2]), r[3]) for r in rows]

    # --- statements --------------------------------------------------------------
    def has_file(self, file_hash: str) -> bool:
        return (
            self.conn.execute(
                "SELECT 1 FROM statements WHERE file_hash = ?", (file_hash,)
            ).fetchone()
            is not None
        )

    def add_statement(
        self,
        account_id: int,
        period: Period,
        file_hash: str,
        recon: Reconciliation,
        total_due: Decimal | None = None,
        due_date: date | None = None,
    ) -> int:
        cur = self.conn.execute(
            """INSERT INTO statements(account_id, period_start, period_end, file_hash,
                   expected, stated, reason, total_due, due_date)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                account_id,
                period.start.isoformat(),
                period.end.isoformat(),
                file_hash,
                str(recon.expected),
                None if recon.stated is None else str(recon.stated),
                recon.reason,
                None if total_due is None else str(total_due),
                None if due_date is None else due_date.isoformat(),
            ),
        )
        return int(cur.lastrowid or 0)

    def statements(self) -> list[StoredStatement]:
        rows = self.conn.execute(
            """SELECT id, account_id, period_start, period_end, expected, stated, reason,
                      total_due, due_date
               FROM statements ORDER BY period_end, id"""
        ).fetchall()
        return [
            StoredStatement(
                id=r[0],
                account_id=r[1],
                period=Period(date.fromisoformat(r[2]), date.fromisoformat(r[3])),
                reconciliation=Reconciliation(
                    Decimal(r[4]), None if r[5] is None else Decimal(r[5]), r[6]
                ),
                total_due=None if r[7] is None else Decimal(r[7]),
                due_date=None if r[8] is None else date.fromisoformat(r[8]),
            )
            for r in rows
        ]

    # --- transactions ------------------------------------------------------------
    def add_transactions(
        self, account_id: int, statement_id: int, txns: list[Txn], categories: list[str]
    ) -> None:
        self.conn.executemany(
            """INSERT INTO transactions(account_id, statement_id, txn_date, description, amount,
                   currency, category)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            [
                (
                    account_id,
                    statement_id,
                    t.txn_date.isoformat(),
                    t.description,
                    str(t.amount),
                    t.currency,
                    cat,
                )
                for t, cat in zip(txns, categories, strict=True)
            ],
        )

    def ledger(self, account_id: int | None = None) -> list[Txn]:
        rows = self.conn.execute(
            """SELECT id, account_id, txn_date, description, amount, currency, category,
                      transfer_group, note
               FROM transactions WHERE ? IS NULL OR account_id = ? ORDER BY txn_date, id""",
            (account_id, account_id),
        ).fetchall()
        return [_txn(r) for r in rows]

    def set_transfer_group(self, txn_ids: tuple[int, int], group: str) -> None:
        self.conn.executemany(
            "UPDATE transactions SET transfer_group = ? WHERE id = ?",
            [(group, txn_id) for txn_id in txn_ids],
        )

    def set_category(self, txn_id: int, category: str) -> None:
        self.conn.execute("UPDATE transactions SET category = ? WHERE id = ?", (category, txn_id))

    def set_note(self, txn_id: int, note: str) -> None:
        self.conn.execute("UPDATE transactions SET note = ? WHERE id = ?", (note, txn_id))

    def splits(self) -> dict[int, list[tuple[str, Decimal]]]:
        out: dict[int, list[tuple[str, Decimal]]] = {}
        for r in self.conn.execute(
            "SELECT transaction_id, category, amount FROM splits ORDER BY id"
        ).fetchall():
            out.setdefault(int(r[0]), []).append((r[1], Decimal(r[2])))
        return out

    def set_splits(self, txn_id: int, parts: list[tuple[str, Decimal]]) -> None:
        self.conn.execute("DELETE FROM splits WHERE transaction_id = ?", (txn_id,))
        self.conn.executemany(
            "INSERT INTO splits(transaction_id, category, amount) VALUES (?, ?, ?)",
            [(txn_id, category, str(amount)) for category, amount in parts],
        )

    # --- settings ----------------------------------------------------------------
    def save_mapping(self, signature: str, mapping: dict[str, str]) -> None:
        self.conn.execute(
            "INSERT OR REPLACE INTO column_mappings(signature, mapping) VALUES (?, ?)",
            (signature, json.dumps(mapping)),
        )

    def get_mapping(self, signature: str) -> dict[str, str] | None:
        row = self.conn.execute(
            "SELECT mapping FROM column_mappings WHERE signature = ?", (signature,)
        ).fetchone()
        return json.loads(row[0]) if row else None

    def user_rules(self) -> list[tuple[str, str]]:
        rows = self.conn.execute(
            "SELECT pattern, category FROM category_rules ORDER BY id DESC"
        ).fetchall()
        return [(r[0], r[1]) for r in rows]

    def add_rule(self, pattern: str, category: str) -> None:
        """Newest rule for a pattern replaces the old one."""
        self.conn.execute("DELETE FROM category_rules WHERE pattern = ?", (pattern.upper(),))
        self.conn.execute(
            "INSERT INTO category_rules(pattern, category) VALUES (?, ?)",
            (pattern.upper(), category),
        )

    def delete_rule(self, pattern: str) -> None:
        self.conn.execute("DELETE FROM category_rules WHERE pattern = ?", (pattern.upper(),))

    def delete_all(self) -> None:
        with self.atomic():
            for table in (
                "splits",
                "transactions",
                "statements",
                "accounts",
                "column_mappings",
                "category_rules",
            ):
                self.conn.execute(f"DELETE FROM {table}")  # noqa: S608 - fixed table names
        self.conn.execute("VACUUM")


def _txn(r: Any) -> Txn:
    return Txn(
        txn_date=date.fromisoformat(r[2]),
        description=r[3],
        amount=Decimal(r[4]),
        account=str(r[1]),
        currency=r[5],
        id=int(r[0]),
        category=r[6],
        transfer_group=r[7],
        note=r[8],
    )
