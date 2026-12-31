from __future__ import annotations

import logging
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from monthly_spend_report import demo
from monthly_spend_report.export import neutralise
from monthly_spend_report.store.db import open_db
from monthly_spend_report.store.repo import Repo
from monthly_spend_report.web.app import create_app

PORT = 47831
URL = f"http://127.0.0.1:{PORT}"
WRITE = {"x-spend-report": "1"}
BANK = (Path(__file__).parent / "fixtures" / "demo_bank_a.csv").read_bytes()
FORM = {"label": "Demo Bank A", "kind": "bank", "corrected": "true"}


@pytest.fixture
def client(repo: Repo, tmp_path: Path) -> TestClient:
    return TestClient(create_app(repo, port=PORT, static_dir=tmp_path), base_url=URL)


@pytest.fixture(scope="module")
def full(tmp_path_factory: pytest.TempPathFactory) -> TestClient:
    folder = tmp_path_factory.mktemp("api")
    repo = Repo(open_db(folder / "demo.db", "k"))
    demo.load_demo(repo)
    return TestClient(create_app(repo, port=PORT, static_dir=folder), base_url=URL)


def upload(client: TestClient, data: bytes, name: str = "a.csv", **form: str) -> Any:
    return client.post(
        "/api/import/review", files={"file": (name, data)}, data=FORM | form, headers=WRITE
    )


# --- local-only guard -----------------------------------------------------------------


@pytest.mark.parametrize(
    "headers",
    [
        {"host": "evil.example"},
        {"host": f"attacker.test:{PORT}"},
        {"origin": "https://evil.example"},
        {"origin": "null"},
        {"sec-fetch-site": "cross-site", "sec-fetch-dest": "empty"},
    ],
)
def test_foreign_requests_are_refused(client: TestClient, headers: dict[str, str]) -> None:
    assert client.get("/api/meta", headers=headers).status_code == 403


def test_writes_need_the_custom_header(client: TestClient) -> None:
    body = {"confirm": "DELETE ALL DATA"}
    assert client.post("/api/data/delete", json=body).status_code == 403
    assert client.post("/api/data/delete", json=body, headers=WRITE).status_code == 200


def test_responses_carry_csp_and_never_cors(client: TestClient) -> None:
    headers = client.get("/api/meta", headers={"origin": URL}).headers
    assert "default-src 'self'" in headers["content-security-policy"]
    assert "access-control-allow-origin" not in headers


# --- numbers and the transactions behind them ------------------------------------------


def test_money_is_never_a_json_number(full: TestClient) -> None:
    def walk(value: Any) -> None:
        assert not isinstance(value, float)
        for child in value.values() if isinstance(value, dict) else value:
            if isinstance(child, dict | list | float):
                walk(child)

    for path in (
        "charges?month=2026-11",
        "overview?month=2026-11",
        "changes?month=2026-11",
        "spending?month=2026-11",
    ):
        walk(full.get(f"/api/{path}").json())
    for path in ("transactions", "recurring", "fees", "checks", "accounts"):
        walk(full.get(f"/api/{path}").json())


def test_every_spending_number_equals_the_transactions_behind_it(full: TestClient) -> None:
    def total(**params: str) -> Decimal:
        query = {"month": "2026-11", "spend": "true"} | params
        return Decimal(full.get("/api/transactions", params=query).json()["total"])

    overview = full.get("/api/overview", params={"month": "2026-11"}).json()
    assert total() == Decimal(overview["spending"])
    assert total(month=overview["previous"]["month"]) == Decimal(overview["previous"]["spending"])
    spending = full.get("/api/spending", params={"month": "2026-11"}).json()
    for group in ("category", "merchant", "account"):
        assert spending[group]
        for item in spending[group]:
            assert total(**{group: item["name"]}) == Decimal(item["amount"]), item
    for step in full.get("/api/changes", params={"month": "2026-11"}).json()["steps"]:
        before = total(month="2026-10", category=step["category"])
        assert total(category=step["category"]) - before == Decimal(step["delta"])


def test_any_two_months_can_be_compared(full: TestClient) -> None:
    body = full.get("/api/changes?month=2026-11&against=2026-08").json()
    for key, month in (("from_total", "2026-08"), ("to_total", "2026-11")):
        assert body[key] == full.get(f"/api/overview?month={month}").json()["spending"]
    assert sum(Decimal(s["delta"]) for s in body["steps"]) == Decimal(body["difference"])
    assert full.get("/api/changes?month=2026-11&against=2026-11").status_code == 400


def test_two_statements_of_one_card_can_be_compared(full: TestClient) -> None:
    statements = full.get("/api/meta").json()["statements"]
    oct_id, nov_id = [
        s["id"]
        for s in statements
        if s["account"] == "Demo Card A" and s["start"][:7] in ("2026-10", "2026-11")
    ]
    body = full.get(f"/api/changes/statements?current={nov_id}&previous={oct_id}").json()

    def total(statement: int, **more: str) -> Decimal:
        query = {"statement": str(statement), "spend": "true"} | more
        return Decimal(full.get("/api/transactions", params=query).json()["total"])

    assert (total(oct_id), total(nov_id)) == (
        Decimal(body["from_total"]),
        Decimal(body["to_total"]),
    )
    assert body["steps"]
    for step in body["steps"]:
        name = step["category"]
        assert total(nov_id, category=name) - total(oct_id, category=name) == Decimal(step["delta"])

    other = next(s["id"] for s in statements if s["account"] == "Demo Card B")
    for current, previous in ((nov_id, nov_id), (nov_id, other), (nov_id, 9999)):
        url = f"/api/changes/statements?current={current}&previous={previous}"
        assert full.get(url).status_code == 400
    assert full.get("/api/transactions?statement=9999").json()["rows"] == []


def test_card_breakdown_adds_up_to_the_total(full: TestClient) -> None:
    body = full.get("/api/transactions?month=2026-11&spend=true").json()
    assert len(body["accounts"]) == 3  # two cards, and rent from one bank
    assert sum(Decimal(a["amount"]) for a in body["accounts"]) == Decimal(body["total"])


def test_charge_totals_equal_the_transactions_behind_them(full: TestClient) -> None:
    body = full.get("/api/charges?month=2026-12").json()
    assert body["first_month"] == "2026-01"
    for group in ("subscriptions", "fees", "hidden"):
        assert body[group]["items"]
        for item in [body[group], *body[group]["items"]]:
            params = {"ids": ",".join(map(str, item["ids"])), "spend": "true"}
            found = full.get("/api/transactions", params=params).json()
            assert Decimal(found["total"]) == Decimal(item["year"])
    fees = full.get("/api/fees").json()  # the demo is one year, so both views agree
    both = Decimal(body["fees"]["year"]) + Decimal(body["hidden"]["year"])
    assert Decimal(fees["total"]) == both


def test_recurring_says_which_card_pays(full: TestClient) -> None:
    paid = {r["merchant"]: r["account"] for r in full.get("/api/recurring").json()}
    assert paid["NETFLIX SUBSCRIPTION"] == "Demo Card A"
    assert paid["SPOTIFY PREMIUM"] == "Demo Card B"


def test_reports_put_the_biggest_amount_first(full: TestClient) -> None:
    spending = full.get("/api/spending?month=2026-11").json()
    lists = {g: [i["amount"] for i in spending[g]] for g in ("category", "merchant", "account")}
    lists["recurring"] = [i["latest"] for i in full.get("/api/recurring").json()]
    lists["fees"] = [i["amount"] for i in full.get("/api/fees").json()["groups"]]
    lists["dues"] = [i["remaining"] for i in full.get("/api/overview?month=2026-11").json()["dues"]]
    for name, amounts in lists.items():
        found = [Decimal(a) for a in amounts]
        assert len(found) > 1 and found == sorted(found, reverse=True), name


def test_first_month_has_nothing_to_compare(full: TestClient) -> None:
    body = full.get("/api/changes", params={"month": "2026-01"}).json()
    assert body["available"] is False and len(body["missing"]["2025-12"]) == 4
    assert full.get("/api/overview?month=2026-01").json()["previous"] is None


@pytest.mark.parametrize("raw", ['=HYPERLINK("x")', "+1+1", "-2+3", "@SUM(A1)", "\tcmd"])
def test_export_neutralises_formulas(client: TestClient, raw: str) -> None:
    assert neutralise(raw) == f"'{raw}"
    quoted = raw.strip().replace('"', '""')
    data = f'Date,Narration,Amount\n04/11/2026,"{quoted}",-5.00\n'.encode()
    token = upload(client, data).json()["token"]
    client.post("/api/import/commit", json={"tokens": [token]}, headers=WRITE)
    line = client.get("/api/export.csv").text.splitlines()[1]
    assert ",-5.00," in line
    if raw[0] != "\t":
        assert f"'{raw[0]}" in line


# --- importing and editing --------------------------------------------------------------


def test_review_then_commit(client: TestClient) -> None:
    body = upload(client, BANK).json()
    assert body["status"] == "ready" and body["verified"] and body["new_rows"] == 4
    assert client.get("/api/transactions").json()["rows"] == []
    commit = {"tokens": [body["token"]]}
    assert client.post("/api/import/commit", json=commit, headers=WRITE).json()["saved"] == 1
    assert len(client.get("/api/transactions").json()["rows"]) == 4
    assert client.post("/api/import/commit", json=commit, headers=WRITE).status_code == 404


def test_unreadable_files_get_a_helpful_state(client: TestClient) -> None:
    assert upload(client, b"%PDF-1.7", "s.pdf").json()["status"] == "unsupported"
    assert upload(client, b"\xff\xd8", "p.jpg").json()["status"] == "unsupported"
    body = upload(client, b"When,What,Money\n04/11/2026,SHOP,-5\n").json()
    assert body["status"] == "needs_mapping" and body["table"][0] == ["When", "What", "Money"]


def test_bad_input_is_rejected(client: TestClient) -> None:
    assert upload(client, BANK, kind="loan").status_code == 422
    assert upload(client, BANK, total_due="lots").status_code == 400
    assert upload(client, b"x" * (11 * 1024 * 1024)).status_code == 413
    assert client.get("/api/overview?month=nope").status_code == 400
    missing = client.post("/api/transactions/999/note", json={"note": "x"}, headers=WRITE)
    assert missing.status_code == 404


def test_edit_category_note_and_split(client: TestClient) -> None:
    token = upload(client, BANK).json()["token"]
    client.post("/api/import/commit", json={"tokens": [token]}, headers=WRITE)
    [row] = client.get("/api/transactions?q=netflix").json()["rows"]
    url = f"/api/transactions/{row['id']}"
    client.post(f"{url}/note", json={"note": "family plan"}, headers=WRITE)
    parts = [{"category": "A", "amount": "600"}, {"category": "B", "amount": "49"}]
    assert client.post(f"{url}/split", json={"parts": parts}, headers=WRITE).status_code == 200
    bad = client.post(f"{url}/split", json={"parts": parts[:1]}, headers=WRITE)
    assert bad.status_code == 400
    [row] = client.get("/api/transactions?q=family").json()["rows"]
    assert row["note"] == "family plan" and len(row["splits"]) == 2


def test_logs_never_hold_personal_details(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    token = upload(client, BANK, "rahul-9876543210.csv").json()["token"]
    client.post("/api/import/commit", json={"tokens": [token]}, headers=WRITE)
    upload(client, b"Date,Narration,Amount\n99/99/2026,ACME SECRET,1\n")
    assert "statements saved: 1" in caplog.text
    for secret in ("NETFLIX", "SALARY", "21450", "649", "ACME", "rahul", "9876", "Demo Bank"):
        assert secret not in caplog.text, secret


def test_the_accounts_add_up_to_everything_in_every_month(full: TestClient) -> None:
    names = [a["name"] for a in full.get("/api/meta").json()["accounts"]]
    for month in ("2026-08", "2026-12"):

        def figures(account: str, month: str = month) -> dict[str, Decimal]:
            query = {"month": month, "account": account}
            top = full.get("/api/overview", params=query).json()
            by_month = full.get("/api/spending", params=query).json()["month"]
            charges = full.get("/api/charges", params=query).json()
            out = {k: Decimal(top[k]) for k in ("income", "spending", "people", "net")}
            out |= {i["name"]: Decimal(i["amount"]) for i in by_month}
            return out | {k: Decimal(charges[k]["year"]) for k in ("fees", "hidden")}

        parts = [figures(n) for n in names]
        assert figures("") == {k: sum(p[k] for p in parts) for k in figures("")}


def test_one_account_changes_by_its_own_spending(full: TestClient) -> None:
    query = {"month": "2026-12", "account": "Demo Card B"}
    changed = full.get("/api/changes", params=query).json()
    assert changed["to_total"] == full.get("/api/overview", params=query).json()["spending"]
    behind = full.get("/api/transactions", params={**query, "spend": True}).json()
    assert behind["total"] == changed["to_total"]


def test_one_account_can_be_complete_when_another_is_missing(client: TestClient) -> None:
    def rows(*days: str) -> bytes:
        return "".join(["Date,Narration,Amount\n", *(f"{d},TEA,-10.00\n" for d in days)]).encode()

    first = {"label": "Bank One", "kind": "bank"}
    both = rows("01/11/2026", "30/11/2026", "01/12/2026", "31/12/2026")
    late = {"label": "Bank Two", "kind": "bank"}
    for data, form in ((both, first), (rows("20/12/2026", "31/12/2026"), late)):
        token = upload(client, data, **form).json()["token"]
        client.post("/api/import/commit", headers=WRITE, json={"tokens": [token]})
    meta = client.get("/api/meta").json()
    own = {a["name"]: a["complete_months"] for a in meta["accounts"]}
    assert meta["complete_months"] == []
    assert own == {"Bank One": ["2026-11", "2026-12"], "Bank Two": []}
    query = {"month": "2026-12"}
    assert not client.get("/api/changes", params=query).json()["available"]
    assert client.get("/api/changes", params={**query, "account": "Bank One"}).json()["available"]


@pytest.mark.parametrize("path", ["overview", "changes", "spending", "charges"])
def test_an_unknown_account_is_an_error_not_a_zero(full: TestClient, path: str) -> None:
    query = {"month": "2026-12", "account": "Nowhere Bank"}
    assert full.get(f"/api/{path}", params=query).status_code == 404


@pytest.mark.parametrize("account", ["", "Demo Bank A", "Demo Card B"])
def test_every_flow_adds_up_and_opens_its_transactions(full: TestClient, account: str) -> None:
    query = {"month": "2026-12", "account": account}
    top = full.get("/api/overview", params=query).json()
    flows = full.get("/api/flows", params=query).json()

    def total(links: list[dict[str, Any]]) -> Decimal:
        return sum((Decimal(f["amount"]) for f in links), Decimal(0))

    for name in ("accounts", "merchants"):
        assert total(flows[name] + flows[f"{name}_refunded"]) == Decimal(top["spending"])
    into = [f for f in flows["in_out"] if f["target"] == "2026-12"]
    out = [f for f in flows["in_out"] if f["source"] == "2026-12"]
    assert into and total(into) == total(out)
    for f in [f for links in flows.values() for f in links if f["query"]]:
        behind = full.get("/api/transactions", params={"account": account, **f["query"]}).json()
        assert abs(Decimal(behind["total"])) == abs(Decimal(f["amount"])), f


def test_label_screen_matches_the_spending_it_covers(client: TestClient) -> None:
    rows = "Date,Narration,Amount\n01/11/2026,LANTERN BOOKS 50100123456789,-120.50\n"
    token = upload(client, rows.encode()).json()["token"]
    client.post("/api/import/commit", json={"tokens": [token]}, headers=WRITE)
    [group] = client.get("/api/label").json()
    assert (group["name"], group["amount"], group["named"]) == ("LANTERN BOOKS", "120.50", True)
    assert "50100123456789" not in str(group)
    for category in ("", "  ", "Uncategorised"):
        body = {"ids": group["ids"], "category": category}
        assert client.post("/api/label", json=body, headers=WRITE).status_code in (400, 422)
    body = {"ids": group["ids"], "category": " Books "}
    assert client.post("/api/label", json=body).status_code == 403
    done = client.post("/api/label", json=body, headers=WRITE).json()
    assert done == {"ids": group["ids"], "category": "Books", "replaced": {}}
    assert client.get("/api/label").json() == []
    assert client.post("/api/label/undo", json=done, headers=WRITE).json() == {"changed": 1}
    assert client.get("/api/label").json() == [group]


def test_reset_month_needs_a_real_request_and_reports_what_went(client: TestClient) -> None:
    token = upload(client, BANK).json()["token"]
    client.post("/api/import/commit", json={"tokens": [token]}, headers=WRITE)
    url = "/api/months/2026-11/reset"
    plan = client.get(url).json()
    assert (plan["transactions"], plan["emptied"]) == (4, ["Demo Bank A"])
    assert client.post(url, json={}).status_code == 403
    assert client.post("/api/months/nonsense/reset", json={}, headers=WRITE).status_code == 400
    assert len(client.get("/api/transactions").json()["rows"]) == 4
    assert client.post(url, json={}, headers=WRITE).json() == plan
    assert client.get("/api/meta").json()["months"] == []
    assert client.get("/api/transactions").json()["rows"] == []
