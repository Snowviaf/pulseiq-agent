"""Self-verify line: no prompt text or model reply appears in logs or traces.

Real logging (the service's JSON formatter, DEBUG on every logger, library loggers included) and
real OpenTelemetry spans (SDK provider with an in-memory exporter) capture a successful call and a
refused call whose provider error quotes the reply. The prompt files' text and the reply must
appear in none of it. The test also checks that the markers did reach the model, so it cannot pass
by sending nothing.
"""

from __future__ import annotations

import io
import logging
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from pydantic_ai.exceptions import ContentFilterError

from pulseiq_agents.agents.diagnostics import DEFINITION
from pulseiq_agents.api.app import create_app
from pulseiq_agents.platform.config import Settings
from pulseiq_agents.platform.logs import JsonLineFormatter
from tests.models import REPLY_TEXT, ScriptedModel
from tests.support import make_services, make_token

BODY: dict[str, Any] = {
    "tenant_id": "STUK",
    "company_code": "STUK",
    "branch_code": "UK",
    "user_id": "RJHA",
    "browser_locale": "en-GB",
    "browser_timezone": "Europe/London",
    "ip_address": None,
}


@pytest.fixture
def captured_logs() -> Iterator[io.StringIO]:
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonLineFormatter())
    root = logging.getLogger()
    previous_level = root.level
    root.addHandler(handler)
    root.setLevel(logging.DEBUG)
    library_levels = {}
    for name in ("httpx", "httpcore", "anthropic", "pydantic_ai"):
        library_levels[name] = logging.getLogger(name).level
        logging.getLogger(name).setLevel(logging.DEBUG)
    yield stream
    root.removeHandler(handler)
    root.setLevel(previous_level)
    for name, level in library_levels.items():
        logging.getLogger(name).setLevel(level)


def _span_text(exporter: InMemorySpanExporter) -> str:
    parts = []
    for span in exporter.get_finished_spans():
        parts.append(span.name)
        parts.append(repr(dict(span.attributes or {})))
        parts.extend(repr(event.attributes) for event in span.events)
        parts.append(repr(span.status.description))
    return "\n".join(parts)


def test_no_prompt_or_reply_in_logs_or_traces(
    settings: Settings, captured_logs: io.StringIO
) -> None:
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    model = ScriptedModel()
    services = make_services(settings, model=model, tracer=provider.get_tracer("test"))

    with TestClient(create_app(services)) as client:
        ok = client.post(
            "/api/v1/diagnostics/model-check",
            json=BODY,
            headers={"Authorization": f"Bearer {make_token()}"},
        )
        model.error = ContentFilterError(f"refused: {REPLY_TEXT}", body=f'"{REPLY_TEXT}"')
        refused = client.post(
            "/api/v1/diagnostics/model-check",
            json=BODY,
            headers={"Authorization": f"Bearer {make_token()}"},
        )

    assert ok.status_code == 200
    assert refused.status_code == 502
    prompt_texts = [DEFINITION.prompt("instructions.md"), DEFINITION.prompt("user.md")]
    sent_to_model = repr(model.seen)
    for text in prompt_texts:
        assert text in sent_to_model  # the markers really were in play

    logs = captured_logs.getvalue()
    spans = _span_text(exporter)
    assert "Model call succeeded" in logs and "Model call failed" in logs  # logging was captured
    assert "chat claude-opus-5-5" in spans  # the model-call spans were captured
    for secret in [*prompt_texts, REPLY_TEXT]:
        assert secret not in logs
        assert secret not in spans
    assert "Bearer" not in logs


def test_an_unexpected_error_is_logged_by_type_and_place_never_its_message(
    settings: Settings, captured_logs: io.StringIO
) -> None:
    """An unexpected exception (not a PydanticAI error) can quote its input, as a validation error
    does. The log line must carry the type and where it was raised, never the message."""
    model = ScriptedModel(error=ValueError(f"bad value: {REPLY_TEXT}"))
    services = make_services(settings, model=model)

    with TestClient(create_app(services)) as client:
        response = client.post(
            "/api/v1/diagnostics/model-check",
            json=BODY,
            headers={"Authorization": f"Bearer {make_token()}"},
        )

    assert response.status_code == 502
    logs = captured_logs.getvalue()
    assert "Model call failed unexpectedly" in logs  # the unexpected-error path was taken
    assert '"error_type": "builtins.ValueError"' in logs
    assert "models.py" in logs  # where it was raised: tests/models.py, ScriptedModel.respond
    assert REPLY_TEXT not in logs


def test_any_logger_passing_exc_info_gets_type_and_place_only(captured_logs: io.StringIO) -> None:
    """A library that logs with exc_info (logger.exception) must not put the message in the file."""

    def fail() -> None:
        raise ValueError(f"input was {REPLY_TEXT}")

    try:
        fail()
    except ValueError:
        logging.getLogger("some.library").exception("library failure")

    logs = captured_logs.getvalue()
    assert "library failure" in logs
    assert '"error_type": "builtins.ValueError"' in logs
    assert REPLY_TEXT not in logs
    assert "Traceback" not in logs
