"""The OpenAPI document FastAPI generates from the routes, made to say what the service really does.

FastAPI cannot see three behaviours that live outside the routes, so they are added here:

* the request envelope sets ``X-Correlation-ID`` on every response;
* errors are ``application/problem+json`` Problem Details (``api/problems.py``), not FastAPI's
  default ``422`` validation error, which this service never sends (a validation error is a 400);
* the 429 carries ``Retry-After``;
* the 401 carries ``WWW-Authenticate`` (expert ruling X46).

The hand-written contract (``contract/openapi-pulseiq-agents.yaml``) is the source of truth; this
document is compared with it by ``tests/test_contract.py`` and ``tools/check_contract.py``.
"""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI
from fastapi.openapi.utils import get_openapi

_CORRELATION_HEADER = {
    "description": "Read from the request if sent, created if not; echoed on every response.",
    "schema": {"type": "string"},
}
_RETRY_AFTER_HEADER = {
    "description": "Seconds until the tenant's next day begins.",
    "required": True,
    "schema": {"type": "integer"},
}
_WWW_AUTHENTICATE_HEADER = {
    "description": (
        '`Bearer` when no token was sent; `Bearer error="invalid_token"` when a token was sent '
        "and refused. Never `error_description`."
    ),
    "required": True,
    "schema": {"type": "string"},
}
_PROBLEM_DETAILS_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["type", "title", "status", "detail", "correlation_id"],
    "properties": {
        "type": {"type": "string"},
        "title": {"type": "string"},
        "status": {"type": "integer"},
        "detail": {"type": "string"},
        "correlation_id": {"type": "string"},
        "trace_id": {"type": "string"},
        "errors": {
            "type": "object",
            "additionalProperties": {"type": "array", "items": {"type": "string"}},
        },
    },
}


def install_openapi(app: FastAPI) -> None:
    """Make ``app.openapi()`` return the corrected document (it is not served over HTTP)."""

    def build() -> dict[str, Any]:
        if app.openapi_schema is None:
            document = get_openapi(
                title=app.title, version=app.version, routes=app.routes, openapi_version="3.1.0"
            )
            app.openapi_schema = corrected(document)
        return app.openapi_schema

    app.openapi = build  # type: ignore[method-assign]


def corrected(document: dict[str, Any]) -> dict[str, Any]:
    """Apply the corrections listed in the module docstring."""
    for path_item in document.get("paths", {}).values():
        for operation in path_item.values():
            responses = operation.get("responses", {})
            responses.pop("422", None)
            for status, response in responses.items():
                response.setdefault("headers", {})["X-Correlation-ID"] = _CORRELATION_HEADER
                if status == "429":
                    response["headers"]["Retry-After"] = _RETRY_AFTER_HEADER
                if status == "401":
                    response["headers"]["WWW-Authenticate"] = _WWW_AUTHENTICATE_HEADER
    schemas = document.setdefault("components", {}).setdefault("schemas", {})
    schemas.pop("HTTPValidationError", None)
    schemas.pop("ValidationError", None)
    schemas["ProblemDetails"] = _PROBLEM_DETAILS_SCHEMA
    return document
