"""CORS, matching what the .NET services allow (``CorsExtensions.cs``), all from configuration.

* An origin is allowed when it is in ``Cors:AllowedOrigins`` (compared ignoring case), or is an
  ``https://`` origin at or under a domain in ``Cors:AllowedOriginSuffixes``. The suffix rule is the
  .NET pattern ``^https://([a-z0-9-]+\\.)*(lovable\\.app|...)$``
  (``CorsExtensions.cs`` lines 14-16), with the domains taken from configuration.
* A preflight (``OPTIONS`` with ``Access-Control-Request-Method``) is answered here, ``204``, before
  any sign-in check runs: the wire contract says a preflight never gets a 401 or 403
  (``lovable-api-verification.md`` section 1).
* Any method and any header, credentials allowed, ``X-Correlation-ID`` exposed, preflight cached for
  600 seconds (``CorsExtensions.cs`` lines 43-47).
* A disallowed origin gets no ``Access-Control-Allow-Origin`` header; the browser then blocks it.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

from starlette.types import ASGIApp, Message, Receive, Scope, Send

_PREFLIGHT_MAX_AGE_SECONDS = "600"


class OriginPolicy:
    """Decides whether an origin is allowed."""

    def __init__(self, allowed_origins: Iterable[str], allowed_suffixes: Iterable[str]) -> None:
        self._exact = {origin.lower().rstrip("/") for origin in allowed_origins}
        suffixes = [suffix.lower().strip(".") for suffix in allowed_suffixes]
        self._suffix_pattern = (
            re.compile(
                r"^https://([a-z0-9-]+\.)*(" + "|".join(re.escape(s) for s in suffixes) + r")$",
                re.IGNORECASE,
            )
            if suffixes
            else None
        )

    def allows(self, origin: str) -> bool:
        if origin.lower() in self._exact:
            return True
        return (
            self._suffix_pattern is not None and self._suffix_pattern.fullmatch(origin) is not None
        )


class NovaCorsMiddleware:
    """A small, explicit CORS middleware (pure ASGI)."""

    def __init__(self, app: ASGIApp, policy: OriginPolicy) -> None:
        self._app = app
        self._policy = policy

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return
        headers = _headers(scope)
        origin = headers.get("origin")
        if scope["method"] == "OPTIONS" and origin and "access-control-request-method" in headers:
            await self._answer_preflight(origin, headers, send)
            return
        if origin is None or not self._policy.allows(origin):
            await self._app(scope, receive, send)
            return

        async def send_with_cors(message: Message) -> None:
            if message["type"] == "http.response.start":
                response_headers = list(message.get("headers", []))
                response_headers.extend(_allow_headers(origin))
                response_headers.append((b"access-control-expose-headers", b"X-Correlation-ID"))
                message["headers"] = response_headers
            await send(message)

        await self._app(scope, receive, send_with_cors)

    async def _answer_preflight(self, origin: str, headers: dict[str, str], send: Send) -> None:
        response_headers: list[tuple[bytes, bytes]] = []
        if not self._policy.allows(origin):
            response_headers.append((b"vary", b"Origin"))
        else:
            response_headers.extend(_allow_headers(origin))  # includes Vary: Origin, once
            response_headers.append(
                (
                    b"access-control-allow-methods",
                    headers["access-control-request-method"].encode("latin-1"),
                )
            )
            requested_headers = headers.get("access-control-request-headers")
            if requested_headers:
                response_headers.append(
                    (b"access-control-allow-headers", requested_headers.encode("latin-1"))
                )
            response_headers.append(
                (b"access-control-max-age", _PREFLIGHT_MAX_AGE_SECONDS.encode())
            )
        await send({"type": "http.response.start", "status": 204, "headers": response_headers})
        await send({"type": "http.response.body", "body": b""})


def _allow_headers(origin: str) -> list[tuple[bytes, bytes]]:
    return [
        (b"access-control-allow-origin", origin.encode("latin-1")),
        (b"access-control-allow-credentials", b"true"),
        (b"vary", b"Origin"),
    ]


def _headers(scope: Scope) -> dict[str, str]:
    return {
        name.decode("latin-1").lower(): value.decode("latin-1") for name, value in scope["headers"]
    }
