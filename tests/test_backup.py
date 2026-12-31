from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest
import sqlcipher3
from fastapi.testclient import TestClient

from monthly_spend_report import demo, service
from monthly_spend_report.store.backup import TABLES, BackupError, make_backup, restore
from monthly_spend_report.store.db import open_db
from monthly_spend_report.store.repo import Repo
from monthly_spend_report.web.app import create_app

# Quotes, and the marks SQLCipher uses for a raw key.
PASSWORD = "it's x'00' \"long\" ₹ enough"  # noqa: S105 - made up
Rows = dict[str, list[tuple[object, ...]]]


def everything(repo: Repo) -> Rows:
    return {
        t: [tuple(r) for r in repo.conn.execute(f"SELECT * FROM {t}")]  # noqa: S608 - fixed names
        for t in TABLES
    }


@pytest.fixture(scope="module")
def made(tmp_path_factory: pytest.TempPathFactory) -> tuple[bytes, Rows]:
    """A backup of the demo with a note, a split and a rule in it, and what it should hold."""
    repo = Repo(open_db(tmp_path_factory.mktemp("made") / "a.db", "one Mac"))
    demo.load_demo(repo)
    first = repo.ledger()[3]
    assert first.id is not None
    service.set_note(repo, first.id, "from grandmother")
    half = abs(first.amount) / 2
    service.split(repo, first.id, [("Gifts", half), ("Travel", abs(first.amount) - half)])
    group = service.to_label(repo)[0]
    service.label_group(repo, {r.id for r in group.rows}, "Books")
    before = everything(repo)
    data = make_backup(repo, PASSWORD)
    assert everything(repo) == before
    assert all(before.values())  # every table has something to lose
    return data, before


def other_mac(tmp_path: Path) -> Repo:
    repo = Repo(open_db(tmp_path / "b.db", "another Mac"))
    repo.conn.execute("INSERT INTO category_rules(pattern, category) VALUES ('OLD', 'Rule')")
    repo.conn.commit()
    return repo


def test_a_backup_brings_everything_back_on_another_mac(
    made: tuple[bytes, Rows], tmp_path: Path
) -> None:
    data, before = made
    repo = other_mac(tmp_path)
    here = everything(repo)
    looked = restore(repo, data, PASSWORD, keep=False)
    assert everything(repo) == here  # a check changes nothing
    assert restore(repo, data, PASSWORD, keep=True) == looked
    assert everything(repo) == before and looked.transactions == len(before["transactions"])
    again = Repo(open_db(tmp_path / "b.db", "another Mac"))  # still this Mac's own key
    assert everything(again) == before


def test_nothing_in_the_file_can_be_read_without_the_password(made: tuple[bytes, Rows]) -> None:
    data, _ = made
    for text in (b"SQLite format", b"Demo", b"NETFLIX", b"grandmother", b"transactions"):
        assert text not in data


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda d: d[:5000] + bytes([d[5000] ^ 1]) + d[5001:], "damaged"),
        (lambda d: d[: len(d) // 2], "damaged or is not a backup"),
        (lambda d: b"", "not a Monthly Spend Report backup"),
        (lambda d: b"Date,Narration,Amount\n" * 400, "damaged or is not a backup"),
    ],
)
def test_a_bad_file_changes_nothing(
    made: tuple[bytes, Rows], tmp_path: Path, change: Callable[[bytes], bytes], message: str
) -> None:
    repo = other_mac(tmp_path)
    here = everything(repo)
    for data, password in ((change(made[0]), PASSWORD), (made[0], "wrong password")):
        with pytest.raises(BackupError, match=message if password == PASSWORD else "password"):
            restore(repo, data, password, keep=True)
        assert everything(repo) == here
    assert restore(repo, made[0], PASSWORD, keep=True).transactions > 0  # and it still works


@pytest.mark.parametrize(
    "sql",
    [
        "UPDATE transactions SET amount = 'lots' WHERE id = 5",
        "UPDATE transactions SET amount = 'NaN' WHERE id = 5",
        "UPDATE transactions SET txn_date = 'yesterday' WHERE id = 5",
        "UPDATE transactions SET account_id = 999 WHERE id = 5",
        "UPDATE column_mappings SET mapping = '{'",
        "ALTER TABLE accounts ADD COLUMN extra TEXT",
        "DROP TABLE splits",
        "CREATE TRIGGER t AFTER INSERT ON splits BEGIN DELETE FROM accounts; END",
        "DROP TABLE splits; CREATE VIEW splits AS SELECT 1 AS id",
    ],
)
def test_a_file_someone_has_altered_is_refused(
    made: tuple[bytes, Rows], tmp_path: Path, sql: str
) -> None:
    path = tmp_path / "altered"
    path.write_bytes(made[0])
    conn = sqlcipher3.connect(str(path))
    escaped = PASSWORD.replace("'", "''")
    conn.execute(f"PRAGMA key = '{escaped}'")
    conn.executescript(sql)
    conn.close()
    repo = other_mac(tmp_path)
    here = everything(repo)
    with pytest.raises(BackupError):
        restore(repo, path.read_bytes(), PASSWORD, keep=True)
    assert everything(repo) == here


def test_backup_and_restore_through_the_app(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("DEBUG")
    repo = Repo(open_db(":memory:", "k"))
    demo.load_demo(repo)
    before = everything(repo)
    write = {"x-spend-report": "1"}
    client = TestClient(
        create_app(repo, port=1, static_dir=tmp_path), base_url="http://127.0.0.1:1"
    )
    assert client.post("/api/backup", json={"password": PASSWORD}).status_code == 403
    short = client.post("/api/backup", json={"password": "short"}, headers=write)
    assert short.status_code == 422
    token = client.post("/api/backup", json={"password": PASSWORD}, headers=write).json()["token"]
    file = client.get(f"/api/backup/{token}")
    assert ".backup" in file.headers["content-disposition"]
    assert client.get("/api/backup/guess").status_code == 404

    client.post("/api/months/2026-11/reset", json={}, headers=write)

    def send(password: str, replace: bool) -> tuple[int, dict[str, object]]:
        form = {"password": password, "replace": str(replace).lower()}
        r = client.post("/api/restore", files={"file": file.content}, data=form, headers=write)
        return r.status_code, r.json()

    assert send("wrong password", True)[0] == 400
    status, looked = send(PASSWORD, False)
    assert status == 200 and looked["now"] != looked["backup"] and everything(repo) != before
    assert send(PASSWORD, True)[0] == 200 and everything(repo) == before
    assert PASSWORD not in caplog.text and "NETFLIX" not in caplog.text
