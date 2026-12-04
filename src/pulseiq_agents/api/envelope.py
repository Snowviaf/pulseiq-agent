"""The outermost middleware: correlation id, request span, request log line, and the 500 answer.

* ``X-Correlation-ID`` is read if sent (and safe), created if not, put on every log line through
  :data:`~pulseiq_agents.platform.logs.CORRELATION_ID`, and set on every response, including a 500.
  (The .NET services had to set it a second time for the 500, G40 in ``CorrelationIdMiddleware.cs``;
  setting it here, outside everything else, covers that case.)
* One server span per request, when tracing is on.
* One log line per request: method, path, status, duration. Never a body or a header value.
* An exception nothing else handled becomes a Problem Details 500, with no stack trace sent. It
  is logged by type and place only, never its message (``logs.error_fields``).
"""

from __future__ import annotations

import logging
import time

from opentelemetry import trace
from opentelemetry.trace import SpanKind, Status, StatusCode
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from pulseiq_agents.api.problems import server_error_response
from pulseiq_agents.platform import telemetry_attributes as attr
from pulseiq_agents.platform.ids import accept_correlation_id
from pulseiq_agents.platform.logs import CORRELATION_ID, error_fields

CORRELATION_HEADER = b"x-correlation-id"

_log = logging.getLogger("pulseiq_agents.request")


class RequestEnvelopeMiddleware:
    """See the module docstring."""

    def __init__(self, app: ASGIApp, tracer: trace.Tracer) -> None:
        self._app = app
        self._tracer = tracer

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return
        sent_id = next(
            (
                value.decode("latin-1")
                for name, value in scope["headers"]
                if name.lower() == CORRELATION_HEADER
            ),
            None,
        )
        correlation_id = accept_correlation_id(sent_id)
        scope.setdefault("state", {})["correlation_id"] = correlation_id
        token = CORRELATION_ID.set(correlation_id)
        method: str = scope["method"]
        path: str = scope["path"]
        status = 500
        response_started = False

        async def send_with_correlation(message: Message) -> None:
            nonlocal status, response_started
            if message["type"] == "http.response.start":
                response_started = True
                status = message["status"]
                headers = [
                    (n, v) for n, v in message.get("headers", []) if n.lower() != CORRELATION_HEADER
                ]
                headers.append((CORRELATION_HEADER, correlation_id.encode("latin-1")))
                message["headers"] = headers
            await send(message)

        started = time.perf_counter()
        with self._tracer.start_as_current_span(
            f"{method} {path}",
            kind=SpanKind.SERVER,
            record_exception=False,  # a stack trace can quote a provider error; see gateway.py
            attributes={
                attr.HTTP_REQUEST_METHOD: method,
                attr.HTTP_ROUTE: path,
                attr.PULSEIQ_CORRELATION_ID: correlation_id,
            },
        ) as span:
            try:
                await self._app(scope, receive, send_with_correlation)
            except Exception as error:  # noqa: BLE001 - last resort: logged by type and place, 500
                _log.error(
                    "Unhandled error",
                    extra={"method": method, "path": path, **error_fields(error)},
                )
                if not response_started:
                    await server_error_response()(scope, receive, send_with_correlation)
            finally:
                duration_ms = round((time.perf_counter() - started) * 1000)
                span.set_attribute(attr.HTTP_RESPONSE_STATUS_CODE, status)
                if status >= 500:
                    span.set_status(Status(StatusCode.ERROR))
                _log.info(
                    "%s %s %s %dms",
                    method,
                    path,
                    status,
                    duration_ms,
                    extra={
                        "method": method,
                        "path": path,
                        "status": status,
                        "duration_ms": duration_ms,
                    },
                )
                CORRELATION_ID.reset(token)
