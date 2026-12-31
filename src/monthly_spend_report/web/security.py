"""Local-only guard: only the dashboard's own host and origin get through.

Binding to 127.0.0.1 stops the network. The Host check stops DNS rebinding. The Origin
check and the required custom header stop other websites from driving the API from
your browser. No CORS headers are ever sent, so browsers refuse cross-origin reads.
"""

from __future__ import annotations

from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

WRITE_HEADER = "x-spend-report"
RESPONSE_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
        "object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
    ),
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
}


class LocalOnlyMiddleware:
    def __init__(self, app: ASGIApp, port: int, max_body: int) -> None:
        self.app = app
        self.hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
        self.max_body = max_body

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        problem = self._problem(scope["method"], Headers(scope=scope))
        if problem:
            status, message = problem
            await JSONResponse({"detail": message}, status)(scope, receive, send)
            return

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message).update(RESPONSE_HEADERS)
            await send(message)

        await self.app(scope, receive, send_with_headers)

    def _problem(self, method: str, headers: Headers) -> tuple[int, str] | None:
        if headers.get("host") not in self.hosts:
            return 403, "host not allowed"
        origin = headers.get("origin")
        if origin is not None and origin not in {f"http://{h}" for h in self.hosts}:
            return 403, "cross-origin request refused"
        if headers.get("sec-fetch-site") == "cross-site" and headers.get("sec-fetch-dest") in (
            "empty",
            "script",
            "image",
        ):
            return 403, "cross-origin request refused"
        if method not in ("GET", "HEAD"):
            if headers.get(WRITE_HEADER) != "1":
                return 403, "missing request header"
            length = headers.get("content-length", "")
            if not length.isdigit():
                return 411, "content length needed"
            if int(length) > self.max_body:
                return 413, "file is larger than 10 MB"
        return None
