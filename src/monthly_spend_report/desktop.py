"""The Mac app: the same dashboard in its own window, without a terminal or a browser."""

from __future__ import annotations

import html
import secrets
import socket
import sys
import threading
import time

import uvicorn
import webview
from webview.menu import Menu, MenuAction

from monthly_spend_report.demo import load_demo
from monthly_spend_report.ledger import LedgerError, open_ledger
from monthly_spend_report.store.db import open_db
from monthly_spend_report.store.repo import Repo
from monthly_spend_report.web.app import create_app

PORT = 47832  # kept the same so the window remembers its theme; any free port works


def start_server(repo: Repo, *, demo: bool) -> str:
    """Serve on this Mac only, on a thread that ends with the app. Returns the address."""
    sock = socket.socket()
    try:
        sock.bind(("127.0.0.1", 0 if demo else PORT))
    except OSError:
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    app = create_app(repo, port=port, demo=demo)
    server = uvicorn.Server(uvicorn.Config(app, log_level="critical", access_log=False))
    threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True).start()
    deadline = time.monotonic() + 15
    while not server.started:
        if time.monotonic() > deadline:
            raise LedgerError("Monthly Spend Report did not start. Quit it and open it again.")
        time.sleep(0.02)
    return f"http://127.0.0.1:{port}"


def open_window(title: str, url: str) -> None:
    webview.create_window(
        title, url, width=1360, height=900, min_size=(420, 600), text_select=True, zoomable=True
    )


def open_sample() -> None:
    repo = Repo(open_db(":memory:", secrets.token_hex(32)))
    load_demo(repo)
    open_window("Monthly Spend Report sample data", start_server(repo, demo=True))


def main() -> None:
    webview.settings["ALLOW_DOWNLOADS"] = True  # Export CSV asks where to save
    try:
        if "--demo" in sys.argv:
            open_sample()
        else:
            open_window("Monthly Spend Report", start_server(open_ledger(), demo=False))
    except LedgerError as exc:
        page = (
            "<body style='font:16px/1.5 system-ui;margin:3rem;max-width:34rem;color-scheme:light "
            f"dark'><h1>Monthly Spend Report cannot open</h1><p>{html.escape(str(exc))}</p></body>"
        )
        webview.create_window("Monthly Spend Report", html=page, width=640, height=360)
    # The dashboard forbids caching, so this keeps only the theme and the hide-amounts choice.
    webview.start(
        private_mode=False, menu=[Menu("Sample", [MenuAction("Open Sample Data", open_sample)])]
    )


if __name__ == "__main__":
    main()
