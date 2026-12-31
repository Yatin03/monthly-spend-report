"""Open the user's own encrypted ledger. Shared by the command line and the Mac app."""

from __future__ import annotations

from pathlib import Path

from keyring.errors import KeyringError

from kharchagatha.store.db import WrongKeyError, get_or_create_key, open_db
from kharchagatha.store.repo import Repo

DATA_DIR = Path.home() / "Library" / "Application Support" / "KharchaGatha"


class LedgerError(RuntimeError):
    """The ledger cannot be opened. The message says what to do about it."""


def open_ledger() -> Repo:
    DATA_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
    path = DATA_DIR / "ledger.db"
    try:
        repo = Repo(open_db(path, get_or_create_key()))
    except WrongKeyError:
        raise LedgerError(
            f"The key in your Keychain does not open {path}. "
            "Restore the 'kharchagatha' Keychain item, or move that file away to start again."
        ) from None
    except KeyringError:
        raise LedgerError(
            "KharchaGatha could not read its key from your Keychain. "
            "Open KharchaGatha again and choose Allow when macOS asks."
        ) from None
    path.chmod(0o600)
    return repo
