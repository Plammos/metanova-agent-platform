"""Governance: trace logging middleware for request/response auditing.

Uses pure ASGI middleware instead of BaseHTTPMiddleware to avoid
the known Starlette deadlock with BackgroundTasks + long-running
async coroutines on the event loop.
"""

import logging
import time
import uuid

from starlette.types import ASGIApp, Receive, Scope, Send

logger = logging.getLogger("governance.trace")


class TraceMiddleware:
    """Attaches trace_id to every request and logs timing + provenance.

    Pure ASGI implementation — avoids BaseHTTPMiddleware's internal
    task barrier that deadlocks with BackgroundTasks.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return

        trace_id = None
        for header_name, header_value in scope.get("headers", []):
            if header_name == b"x-trace-id":
                trace_id = header_value.decode("latin-1")
                break
        if not trace_id:
            trace_id = str(uuid.uuid4())[:12]

        # Store trace_id in scope state for downstream access
        scope.setdefault("state", {})["trace_id"] = trace_id

        path = scope.get("path", "?")
        method = scope.get("method", "?")
        start = time.perf_counter()
        status_code = 0

        async def send_wrapper(message) -> None:
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = message.get("status", 0)
                headers = list(message.get("headers", []))
                headers.append((b"x-trace-id", trace_id.encode("latin-1")))
                elapsed_ms = round((time.perf_counter() - start) * 1000, 2)
                headers.append((b"x-response-time", f"{elapsed_ms}ms".encode("latin-1")))
                message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, send_wrapper)

        elapsed_ms = round((time.perf_counter() - start) * 1000, 2)
        logger.info(
            "%s %s %s → %s (%sms)",
            trace_id,
            method,
            path,
            status_code,
            elapsed_ms,
        )
