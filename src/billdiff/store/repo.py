"""Repository: the only place SQL lives. Returns core types, never raw rows."""

from __future__ import annotations

import json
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
    reason: str


class Repo:
    def __init__(self, conn: sqlcipher3.Connection) -> None:
        self.conn = conn

    # --- accounts ----------------------------------------------------------------
    def ensure_account(self, label: str, kind: AccountKind, last4: str) -> int:
        row = self.conn.execute(
            "SELECT id FROM accounts WHERE kind = ? AND last4 = ?", (kind.value, last4)
        ).fetchone()
        if row:
            return int(row[0])
        cur = self.conn.execute(
            "INSERT INTO accounts(label, kind, last4) VALUES (?, ?, ?)", (label, kind.value, last4)
        )
        self.conn.commit()
        return int(cur.lastrowid or 0)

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
        self, account_id: int, period: Period, file_hash: str, recon: Reconciliation
    ) -> int:
        cur = self.conn.execute(
            """INSERT INTO statements(account_id, period_start, period_end, file_hash,
                   expected, stated, gap, verified, reason)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                account_id,
                period.start.isoformat(),
                period.end.isoformat(),
                file_hash,
                str(recon.expected),
                None if recon.stated is None else str(recon.stated),
                None if recon.gap is None else str(recon.gap),
                int(recon.verified),
                recon.reason,
            ),
        )
        return int(cur.lastrowid or 0)

    def statements(self) -> list[StoredStatement]:
        rows = self.conn.execute(
            "SELECT id, account_id, period_start, period_end, expected, stated, verified, reason "
            "FROM statements ORDER BY id"
        ).fetchall()
        out = []
        for r in rows:
            stated = None if r[5] is None else Decimal(r[5])
            rec = Reconciliation(Decimal(r[4]), stated, r[7])
            out.append(
                StoredStatement(
                    r[0],
                    r[1],
                    Period(date.fromisoformat(r[2]), date.fromisoformat(r[3])),
                    rec,
                    r[7],
                )
            )
        return out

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
        self.conn.commit()

    def ledger(self) -> list[Txn]:
        rows = self.conn.execute(
            """SELECT id, account_id, txn_date, description, amount, currency, category,
                      transfer_group
               FROM transactions ORDER BY txn_date, id"""
        ).fetchall()
        return [_txn(r) for r in rows]

    def stored_for_account(self, account_id: int) -> list[Txn]:
        rows = self.conn.execute(
            """SELECT id, account_id, txn_date, description, amount, currency, category,
                      transfer_group
               FROM transactions WHERE account_id = ? ORDER BY txn_date, id""",
            (account_id,),
        ).fetchall()
        return [_txn(r) for r in rows]

    def set_transfer_group(self, txn_ids: tuple[int, int], group: str) -> None:
        self.conn.executemany(
            "UPDATE transactions SET transfer_group = ? WHERE id = ?",
            [(group, txn_ids[0]), (group, txn_ids[1])],
        )
        self.conn.commit()

    def update_txn(
        self, txn_id: int, *, category: str | None = None, note: str | None = None
    ) -> None:
        if category is not None:
            self.conn.execute(
                "UPDATE transactions SET category = ? WHERE id = ?", (category, txn_id)
            )
        if note is not None:
            self.conn.execute("UPDATE transactions SET note = ? WHERE id = ?", (note, txn_id))
        self.conn.commit()

    def txn_note(self, txn_id: int) -> str:
        row = self.conn.execute("SELECT note FROM transactions WHERE id = ?", (txn_id,)).fetchone()
        return str(row[0]) if row else ""

    # --- settings ----------------------------------------------------------------
    def save_mapping(self, signature: str, mapping: dict[str, str]) -> None:
        self.conn.execute(
            "INSERT OR REPLACE INTO column_mappings(signature, mapping) VALUES (?, ?)",
            (signature, json.dumps(mapping)),
        )
        self.conn.commit()

    def get_mapping(self, signature: str) -> dict[str, str] | None:
        row = self.conn.execute(
            "SELECT mapping FROM column_mappings WHERE signature = ?", (signature,)
        ).fetchone()
        return json.loads(row[0]) if row else None

    def user_rules(self) -> list[tuple[str, str]]:
        rows = self.conn.execute(
            "SELECT pattern, category FROM category_rules ORDER BY priority DESC, id"
        ).fetchall()
        return [(r[0], r[1]) for r in rows]

    def add_rule(self, pattern: str, category: str) -> None:
        self.conn.execute(
            "INSERT INTO category_rules(pattern, category, priority) VALUES (?, ?, 1)",
            (pattern.upper(), category),
        )
        self.conn.commit()

    def delete_all(self) -> None:
        for table in (
            "transactions",
            "statements",
            "accounts",
            "column_mappings",
            "category_rules",
        ):
            self.conn.execute(f"DELETE FROM {table}")  # noqa: S608 - fixed table names
        self.conn.commit()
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
    )
