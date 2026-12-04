"""Correlation id, Problem Details, CORS and the health route, through the real application."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi import APIRouter
from fastapi.testclient import TestClient

from pulseiq_agents.api.app import create_app
from pulseiq_agents.platform.config import Settings
from tests.support import make_services

NOVA_ORIGIN = "https://novadhruv.lovable.app"


@pytest.fixture
def client(settings: Settings) -> Iterator[TestClient]:
    app = create_app(make_services(settings))

    broken = APIRouter()

    @broken.post("/test/boom")
    async def boom() -> None:
        raise RuntimeError("secret internal detail")

    app.include_router(broken)
    with TestClient(app, raise_server_exceptions=False) as test_client:
        yield test_client


def test_health_is_200_without_a_token(client: TestClient) -> None:
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "Healthy"}


def test_correlation_id_is_echoed_when_sent(client: TestClient) -> None:
    response = client.get("/health", headers={"X-Correlation-ID": "abc-123"})

    assert response.headers["X-Correlation-ID"] == "abc-123"


def test_correlation_id_is_created_when_not_sent(client: TestClient) -> None:
    response = client.get("/health")

    assert len(response.headers["X-Correlation-ID"]) == 36  # a uuid


def test_unsafe_correlation_id_is_replaced(client: TestClient) -> None:
    response = client.get("/health", headers={"X-Correlation-ID": "bad value\twith tab"})

    assert response.headers["X-Correlation-ID"] != "bad value\twith tab"


def test_unknown_route_is_a_404_problem(client: TestClient) -> None:
    response = client.post("/api/v1/nothing-here", headers={"X-Correlation-ID": "c-404"})

    assert response.status_code == 404
    assert response.headers["content-type"] == "application/problem+json"
    assert response.json() == {
        "type": "about:blank",
        "title": "Not found",
        "status": 404,
        "detail": "Not found.",
        "correlation_id": "c-404",
    }


def test_unhandled_error_is_a_500_problem_without_the_cause(client: TestClient) -> None:
    response = client.post("/test/boom", headers={"X-Correlation-ID": "c-500"})

    assert response.status_code == 500
    assert response.headers["X-Correlation-ID"] == "c-500"
    body = response.json()
    assert body["detail"] == "An unexpected error occurred."
    assert body["correlation_id"] == "c-500"
    assert "secret internal detail" not in response.text


def test_preflight_from_an_allowed_origin_is_204_with_cors_headers(client: TestClient) -> None:
    response = client.options(
        "/api/v1/diagnostics/model-check",
        headers={
            "Origin": NOVA_ORIGIN,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type,authorization",
        },
    )

    assert response.status_code == 204
    assert response.headers["Access-Control-Allow-Origin"] == NOVA_ORIGIN
    assert response.headers["Access-Control-Allow-Credentials"] == "true"
    assert response.headers["Access-Control-Allow-Headers"] == "content-type,authorization"
    assert response.headers["Access-Control-Max-Age"] == "600"
    assert response.headers.get_list("vary") == ["Origin"]  # once, not repeated


def test_preflight_from_an_exact_configured_origin_is_allowed(client: TestClient) -> None:
    response = client.options(
        "/api/v1/diagnostics/model-check",
        headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "POST"},
    )

    assert response.headers["Access-Control-Allow-Origin"] == "http://localhost:5173"


@pytest.mark.parametrize(
    "origin",
    [
        "https://evil.example.com",
        "http://novadhruv.lovable.app",  # suffix rule is https only
        "https://novadhruv.lovable.app.evil.com",
        "https://notlovable.app",
    ],
)
def test_preflight_from_a_disallowed_origin_has_no_allow_origin(
    client: TestClient, origin: str
) -> None:
    response = client.options(
        "/api/v1/diagnostics/model-check",
        headers={"Origin": origin, "Access-Control-Request-Method": "POST"},
    )

    assert "Access-Control-Allow-Origin" not in response.headers


def test_simple_response_to_an_allowed_origin_exposes_the_correlation_header(
    client: TestClient,
) -> None:
    response = client.get("/health", headers={"Origin": NOVA_ORIGIN})

    assert response.headers["Access-Control-Allow-Origin"] == NOVA_ORIGIN
    assert response.headers["Access-Control-Expose-Headers"] == "X-Correlation-ID"


def test_only_health_routes_are_get(client: TestClient) -> None:
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert client.get(path).status_code == 404


def test_an_unhandled_error_is_logged_by_type_and_place_never_its_message(
    client: TestClient,
) -> None:
    """The log line ties to the response by correlation id; the message never reaches the log."""
    import io
    import logging

    from pulseiq_agents.platform.logs import JsonLineFormatter

    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonLineFormatter())
    root = logging.getLogger()
    root.addHandler(handler)
    try:
        response = client.post("/test/boom", headers={"X-Correlation-ID": "c-unhandled"})
    finally:
        root.removeHandler(handler)

    assert response.status_code == 500
    logs = stream.getvalue()
    assert "Unhandled error" in logs
    assert '"correlation_id": "c-unhandled"' in logs
    assert '"error_type": "builtins.RuntimeError"' in logs
    assert "test_api_envelope.py" in logs  # where it was raised
    assert '"raised_in_function": "boom"' in logs
    assert "secret internal detail" not in logs
