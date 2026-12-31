"""Encrypted SQLite (SQLCipher). The key lives in the macOS Keychain, never on disk."""

from __future__ import annotations

import secrets
from pathlib import Path

import keyring
import sqlcipher3

KEYCHAIN_SERVICE = "monthly-spend-report"
KEYCHAIN_ACCOUNT = "database-key"


class WrongKeyError(RuntimeError):
    """The database cannot be decrypted with this key."""


def get_or_create_key(service: str = KEYCHAIN_SERVICE) -> str:
    key = keyring.get_password(service, KEYCHAIN_ACCOUNT)
    if key is None:
        key = secrets.token_hex(32)
        keyring.set_password(service, KEYCHAIN_ACCOUNT, key)
    return key


def delete_key(service: str = KEYCHAIN_SERVICE) -> None:
    try:
        keyring.delete_password(service, KEYCHAIN_ACCOUNT)
    except keyring.errors.PasswordDeleteError:
        pass


SCHEMA = """
CREATE TABLE IF NOT EXISTS accounts (
    id INTEGER PRIMARY KEY,
    label TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('bank', 'card')),
    last4 TEXT NOT NULL CHECK (length(last4) = 4),
    currency TEXT NOT NULL DEFAULT 'INR',
    UNIQUE (kind, last4)
);
CREATE TABLE IF NOT EXISTS statements (
    id INTEGER PRIMARY KEY,
    account_id INTEGER NOT NULL REFERENCES accounts(id),
    period_start TEXT NOT NULL,
    period_end TEXT NOT NULL,
    file_hash TEXT NOT NULL,
    expected TEXT,
    stated TEXT,
    total_due TEXT,
    due_date TEXT,
    reason TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE (file_hash)
);
CREATE TABLE IF NOT EXISTS transactions (
    id INTEGER PRIMARY KEY,
    account_id INTEGER NOT NULL REFERENCES accounts(id),
    statement_id INTEGER NOT NULL REFERENCES statements(id),
    txn_date TEXT NOT NULL,
    description TEXT NOT NULL,
    amount TEXT NOT NULL,
    currency TEXT NOT NULL DEFAULT 'INR',
    category TEXT NOT NULL DEFAULT 'Uncategorised',
    transfer_group TEXT,
    note TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS txn_account_date ON transactions(account_id, txn_date);
CREATE TABLE IF NOT EXISTS splits (
    id INTEGER PRIMARY KEY,
    transaction_id INTEGER NOT NULL REFERENCES transactions(id) ON DELETE CASCADE,
    category TEXT NOT NULL,
    amount TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS column_mappings (
    signature TEXT PRIMARY KEY,
    mapping TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS category_rules (
    id INTEGER PRIMARY KEY,
    pattern TEXT NOT NULL,
    category TEXT NOT NULL
);
"""


def open_db(path: str | Path, key: str) -> sqlcipher3.Connection:
    # One event loop uses this connection and never runs two queries at once, so sharing it
    # across the server's threads is safe. The API handlers are async for this reason.
    conn = sqlcipher3.connect(str(path), check_same_thread=False)
    escaped = key.replace("'", "''")  # PRAGMA cannot take bound parameters
    conn.execute(f"PRAGMA key = '{escaped}'")
    try:
        conn.execute("SELECT count(*) FROM sqlite_master").fetchone()
    except sqlcipher3.DatabaseError as exc:
        conn.close()
        raise WrongKeyError("database key does not match this file") from exc
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA)
    conn.row_factory = sqlcipher3.Row
    return conn
