"""OpenTelemetry tracing: on when ``OpenTelemetry:OtlpEndpoint`` is set, off otherwise.

The tracer is built once and passed in; nothing here sets the process-wide global provider.

The exporter speaks OTLP over HTTP. The .NET services export over gRPC to port 4317
(``appsettings.template.json``), so this service's endpoint is the collector's OTLP/HTTP address,
usually port 4318. A value without a path gets ``/v1/traces`` added.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import urlsplit

from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor

from pulseiq_agents.platform.config import SERVICE_NAME, OpenTelemetrySettings

TRACER_NAME = "pulseiq_agents"


@dataclass(frozen=True)
class Telemetry:
    """The tracer every part of the service uses, and how to flush it at shut-down."""

    tracer: trace.Tracer
    shutdown: Callable[[], None]


def build_telemetry(settings: OpenTelemetrySettings, service_version: str) -> Telemetry:
    """A recording tracer exporting to the endpoint, or a no-op tracer when none is set."""
    if not settings.otlp_endpoint:
        return Telemetry(tracer=trace.NoOpTracer(), shutdown=lambda: None)
    provider = TracerProvider(
        resource=Resource.create({"service.name": SERVICE_NAME, "service.version": service_version})
    )
    provider.add_span_processor(
        BatchSpanProcessor(OTLPSpanExporter(endpoint=traces_url(settings.otlp_endpoint)))
    )
    return Telemetry(tracer=provider.get_tracer(TRACER_NAME), shutdown=provider.shutdown)


def traces_url(endpoint: str) -> str:
    """The OTLP/HTTP traces URL for a configured endpoint."""
    if urlsplit(endpoint).path in ("", "/"):
        return endpoint.rstrip("/") + "/v1/traces"
    return endpoint


def current_trace_id() -> str | None:
    """The active trace id as 32 hex digits, or ``None`` when no trace is recording."""
    context = trace.get_current_span().get_span_context()
    if not context.is_valid:
        return None
    return format(context.trace_id, "032x")
