from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from kharchagatha import service
from kharchagatha.core.types import AccountKind
from kharchagatha.store.db import open_db
from kharchagatha.store.repo import Repo

Import = Callable[..., service.ImportReview]


@pytest.fixture
def repo(tmp_path: Path) -> Repo:
    return Repo(open_db(tmp_path / "t.db", "test-key"))


@pytest.fixture
def review(repo: Repo) -> Import:
    def run(text: str, kind: str = "bank", last4: str = "1234", **more: object):  # type: ignore[no-untyped-def]
        return service.review_import(
            repo,
            filename="x.csv",
            data=text.encode(),
            account_label="Demo",
            account_kind=AccountKind(kind),
            last4=last4,
            **more,  # type: ignore[arg-type]
        )

    return run
