"""RFC 9457 Problem Details: the only error shape this service sends.

The shape follows the .NET services (``ProblemDetailsSetupExtensions.cs``): ``type``, ``title``,
``status``, ``detail``, ``correlation_id`` always, ``trace_id`` when a trace is active, and an
``errors`` dictionary on a 400. ``instance`` is never sent. ``detail`` is always a fixed, safe
sentence: a cause or a library's message never goes to the caller; it goes to the log.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from pulseiq_agents.platform.errors import ProblemError
from pulseiq_agents.platform.logs import CORRELATION_ID
from pulseiq_agents.platform.telemetry import current_trace_id

PROBLEM_MEDIA_TYPE = "application/problem+json"
BLANK_TYPE = "about:blank"

_log = logging.getLogger(__name__)

# The fixed, client-safe detail per status: ProblemDetailsSetupExtensions.cs lines 58-74 (D130).
_SAFE_DETAIL: Mapping[int, str] = {
    400: "The request is invalid.",
    401: "Sign-in required.",
    403: "You don't have access to this.",
    404: "Not found.",
    405: "This action is not allowed here.",
    409: "This conflicts with a newer change.",
    413: "The request is too large.",
    415: "This content type is not supported.",
    422: "The request could not be processed.",
    429: "Too many requests. Please try again shortly.",
    503: "The service is temporarily unavailable. Please try again shortly.",
}
_FIELD_ERRORS_DETAIL = "One or more fields are invalid."
_SERVER_ERROR_DETAIL = "An unexpected error occurred."

# Titles: 400, 403 and 404 as architecture-decisions.md section 13 gives them;
# the others are the HTTP reason phrase.
_TITLE: Mapping[int, str] = {
    400: "Validation failed",
    401: "Unauthorized",
    403: "Forbidden",
    404: "Not found",
    405: "Method Not Allowed",
    413: "Payload Too Large",
    415: "Unsupported Media Type",
    500: "Internal Server Error",
}


def safe_detail(status: int) -> str:
    """The fixed detail for a status."""
    if status >= 500 and status != 503:
        return _SERVER_ERROR_DETAIL
    return _SAFE_DETAIL.get(status, "The request could not be completed.")


def problem_response(
    status: int,
    *,
    type_uri: str = BLANK_TYPE,
    title: str | None = None,
    detail: str | None = None,
    errors: Mapping[str, Sequence[str]] | None = None,
    headers: Mapping[str, str] | None = None,
    extensions: Mapping[str, Any] | None = None,
) -> JSONResponse:
    """Build a Problem Details response with the correlation id and, if any, the trace id."""
    body: dict[str, Any] = {
        "type": type_uri,
        "title": title or _TITLE.get(status, "Error"),
        "status": status,
        "detail": detail or safe_detail(status),
    }
    if errors is not None:
        body["errors"] = {field: list(messages) for field, messages in errors.items()}
    body["correlation_id"] = CORRELATION_ID.get()
    body.update(extensions or {})
    trace_id = current_trace_id()
    if trace_id is not None:
        body["trace_id"] = trace_id
    return JSONResponse(
        body, status_code=status, media_type=PROBLEM_MEDIA_TYPE, headers=dict(headers or {})
    )


def server_error_response() -> JSONResponse:
    """The 500 answer for an unhandled exception."""
    return problem_response(500)


def install_problem_handlers(app: FastAPI) -> None:
    """Register the one mapping from exceptions to Problem Details."""
    app.add_exception_handler(ProblemError, _handle_problem_error)
    app.add_exception_handler(RequestValidationError, _handle_validation_error)
    app.add_exception_handler(StarletteHTTPException, _handle_http_exception)


async def _handle_problem_error(_request: Request, error: Exception) -> JSONResponse:
    assert isinstance(error, ProblemError)  # noqa: S101 - registered for ProblemError only
    level = logging.WARNING if error.status < 500 else logging.ERROR
    _log.log(
        level,
        "Request refused: %s",
        error.log_message,
        extra={"problem_type": error.type_uri, "status": error.status},
    )
    return problem_response(
        error.status,
        type_uri=error.type_uri,
        title=error.title,
        detail=error.detail,
        errors=error.errors,
        headers=error.headers,
    )


async def _handle_validation_error(_request: Request, error: Exception) -> JSONResponse:
    assert isinstance(error, RequestValidationError)  # noqa: S101 - registered for this type only
    errors = validation_errors_by_field(error.errors())
    _log.info("Request body invalid", extra={"invalid_fields": ",".join(sorted(errors))})
    return problem_response(400, detail=_FIELD_ERRORS_DETAIL, errors=errors)


async def _handle_http_exception(_request: Request, error: Exception) -> JSONResponse:
    assert isinstance(error, StarletteHTTPException)  # noqa: S101 - registered for this type only
    return problem_response(error.status_code)


def validation_errors_by_field(problems: Sequence[Mapping[str, Any]]) -> dict[str, list[str]]:
    """Pydantic's error list as Nova's ``errors`` dictionary: field name to messages.

    The messages are written here, not taken from the input, so a caller's value is never echoed.
    """
    errors: dict[str, list[str]] = {}
    for problem in problems:
        location = [str(part) for part in problem.get("loc", ()) if part != "body"]
        field = "body" if problem.get("type") == "json_invalid" else ".".join(location) or "body"
        errors.setdefault(field, []).append(_message_for(problem.get("type", ""), field, problem))
    return errors


def _message_for(error_type: str, field: str, problem: Mapping[str, Any]) -> str:
    if error_type == "missing":
        return "A JSON request body is required." if field == "body" else f"{field} is required."
    if error_type == "extra_forbidden":
        return f"{field} is not a field of this request."
    if error_type == "json_invalid":
        return "The request body is not valid JSON."
    if field == "body":
        return "The request body must be a JSON object."
    return str(problem.get("msg", "This value is not valid."))
