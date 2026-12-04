"""Structured logging: one JSON object per line, to rotating files and to standard error.

Every line carries the correlation id of the request or command that wrote it.

Privacy rule: log sizes, timings, model names, cost and ids only. Never prompt text, model
replies, transcripts or email text. Code that calls a model must log the type of a provider error,
never its message, because some provider errors quote the reply.
"""

from __future__ import annotations

import json
import logging
import logging.handlers
import sys
import traceback
from contextvars import ContextVar
from datetime import UTC, datetime
from pathlib import Path

from pulseiq_agents.platform.config import LoggingSettings

CORRELATION_ID: ContextVar[str | None] = ContextVar("pulseiq_agents_correlation_id", default=None)
"""The correlation id of the current request or command.

A ``ContextVar`` holds a separate value for each request (each asyncio task), so this is not
shared mutable state: it is how the id reaches log lines without being passed to every function.
"""

LOG_FILE_NAME = "pulseiq-agents.log"

# Libraries that log request details at INFO or DEBUG. Kept at WARNING so that nothing they print
# (URLs with parameters, request bodies at DEBUG) reaches our files.
_QUIET_LIBRARIES = ("httpx", "httpx2", "httpcore", "anthropic", "pydantic_ai", "urllib3")

_STANDARD_RECORD_FIELDS = frozenset(vars(logging.makeLogRecord({})).keys()) | {"message", "asctime"}


class JsonLineFormatter(logging.Formatter):
    """Formats a record as one JSON object: time, level, logger, message, correlation id, extras."""

    def format(self, record: logging.LogRecord) -> str:
        entry: dict[str, object] = {
            "time": datetime.fromtimestamp(record.created, tz=UTC).strftime(
                "%Y-%m-%dT%H:%M:%S.%fZ"
            ),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "correlation_id": CORRELATION_ID.get(),
        }
        for key, value in vars(record).items():
            if key not in _STANDARD_RECORD_FIELDS and not key.startswith("_"):
                entry[key] = (
                    value if isinstance(value, (str, int, float, bool, type(None))) else str(value)
                )
        if record.exc_info and record.exc_info[1] is not None:
            # Any logger, a library's included, that passes exc_info gets the same rule as our
            # own code: type and place only, never the message or the traceback.
            entry.update(error_fields(record.exc_info[1]))
        return json.dumps(entry, ensure_ascii=False)


def configure_logging(settings: LoggingSettings, *, to_file: bool = True) -> None:
    """Configure the root logger once at start-up."""
    formatter = JsonLineFormatter()
    handlers: list[logging.Handler] = [logging.StreamHandler(sys.stderr)]
    if to_file:
        directory = Path(settings.directory)
        directory.mkdir(parents=True, exist_ok=True)
        handlers.append(
            logging.handlers.RotatingFileHandler(
                directory / LOG_FILE_NAME,
                maxBytes=settings.max_file_megabytes * 1024 * 1024,
                backupCount=settings.file_count,
                encoding="utf-8",
            )
        )
    root = logging.getLogger()
    for existing in list(root.handlers):
        root.removeHandler(existing)
    for handler in handlers:
        handler.setFormatter(formatter)
        root.addHandler(handler)
    root.setLevel(settings.level)
    for name in _QUIET_LIBRARIES:
        logging.getLogger(name).setLevel(logging.WARNING)


def error_fields(error: BaseException) -> dict[str, object]:
    """Log fields for an unexpected exception: its type and where it was raised. Nothing else.

    Never the message and never a traceback: a message can quote what the code was handling (a
    validation error prints its input; a provider error can quote a model reply). The correlation
    id on the same log line ties it to the response.
    """
    frames = traceback.extract_tb(error.__traceback__)
    where = frames[-1] if frames else None
    return {
        "error_type": f"{type(error).__module__}.{type(error).__qualname__}",
        "raised_in_file": where.filename if where else None,
        "raised_at_line": where.lineno if where else None,
        "raised_in_function": where.name if where else None,
    }
