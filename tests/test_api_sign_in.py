"""Sign-in and request-context rules through the real application, on a probe route."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import timedelta
from typing import Any

import pytest
from fastapi import APIRouter
from fastapi.testclient import TestClient

from pulseiq_agents.api.app import create_app
from pulseiq_agents.api.request_context import RequestContext
from pulseiq_agents.api.security import Caller
from pulseiq_agents.platform.config import Settings
from pulseiq_agents.platform.errors import SignInTooOldError
from tests.support import make_services, make_token


class ProbeRequest(RequestContext):
    filter_text: str | None = None


def context(**overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "tenant_id": "STUK",
        "company_code": "STUK",
        "branch_code": "UK",
        "user_id": "RJHA",
        "browser_locale": "en-GB",
        "browser_timezone": "Europe/London",
        "ip_address": "203.0.113.42",
    }
    body.update(overrides)
    return body


@pytest.fixture
def client(settings: Settings) -> Iterator[TestClient]:
    app = create_app(make_services(settings))
    probe = APIRouter()

    @probe.post("/api/v1/probe")
    async def probe_route(request: ProbeRequest, principal: Caller) -> dict[str, str]:
        return {"user_id": principal.user_id, "tenant_id": principal.tenant_id}

    @probe.post("/api/v1/probe-long-work")
    async def probe_long_work(request: ProbeRequest, principal: Caller) -> dict[str, str]:
        raise SignInTooOldError("probe: the token expires too soon")

    app.include_router(probe)
    with TestClient(app) as test_client:
        yield test_client


def auth(token: str | None = None) -> dict[str, str]:
    return {"Authorization": f"Bearer {token or make_token()}"}


def test_no_token_is_401_in_the_nova_format_with_a_correlation_id(client: TestClient) -> None:
    response = client.post("/api/v1/probe", json=context(), headers={"X-Correlation-ID": "c-401"})

    assert response.status_code == 401
    assert response.headers["content-type"] == "application/problem+json"
    assert response.json() == {
        "type": "about:blank",
        "title": "Unauthorized",
        "status": 401,
        "detail": "Sign-in required.",
        "correlation_id": "c-401",
    }


def test_bad_token_is_401(client: TestClient) -> None:
    response = client.post("/api/v1/probe", json=context(), headers=auth("not.a.token"))

    assert response.status_code == 401


# --- WWW-Authenticate on every 401 (expert ruling X46) -------------------------------------------

NO_TOKEN = "Bearer"
TOKEN_REFUSED = 'Bearer error="invalid_token"'


def _challenge(response: Any) -> str:
    assert response.status_code == 401
    challenges = response.headers.get_list("www-authenticate")
    assert len(challenges) == 1, challenges
    assert "error_description" not in response.text
    return str(challenges[0])


def test_no_token_challenges_with_the_bare_scheme(client: TestClient) -> None:
    assert _challenge(client.post("/api/v1/probe", json=context())) == NO_TOKEN


def test_another_scheme_counts_as_no_token(client: TestClient) -> None:
    response = client.post(
        "/api/v1/probe", json=context(), headers={"Authorization": "Basic cmpoYTpwdw=="}
    )

    assert _challenge(response) == NO_TOKEN


@pytest.mark.parametrize(
    "token",
    [
        "not.a.token",
        make_token(expires_in=timedelta(minutes=-10)),
        make_token(audience="another-api"),
        make_token(issuer="https://someone-else.example"),
        make_token(kid="unknown-kid"),
    ],
    ids=["unreadable", "expired", "wrong-audience", "wrong-issuer", "unknown-kid"],
)
def test_a_refused_token_challenges_with_invalid_token_only(client: TestClient, token: str) -> None:
    response = client.post("/api/v1/probe", json=context(), headers=auth(token))

    assert _challenge(response) == TOKEN_REFUSED
    assert response.json()["type"] == "about:blank"  # the body is unchanged


def test_sign_in_too_old_challenges_with_invalid_token(client: TestClient) -> None:
    response = client.post("/api/v1/probe-long-work", json=context(), headers=auth())

    assert _challenge(response) == TOKEN_REFUSED
    assert response.json()["type"] == "urn:nova:pulseiq-agents:sign-in-too-old"


def test_no_other_status_carries_a_challenge(client: TestClient) -> None:
    for response in (
        client.post("/api/v1/probe", json=context(tenant_id="BTDK"), headers=auth()),  # 403
        client.post("/api/v1/probe", json=context(made_up_field=1), headers=auth()),  # 400
        client.post("/api/v1/probe", json=context(), headers=auth()),  # 200
    ):
        assert "www-authenticate" not in response.headers, response.status_code


def test_valid_token_and_matching_context_is_200(client: TestClient) -> None:
    response = client.post("/api/v1/probe", json=context(), headers=auth())

    assert response.status_code == 200
    assert response.json() == {"user_id": "RJHA", "tenant_id": "STUK"}


def test_identity_comes_from_the_token_and_user_case_is_ignored(client: TestClient) -> None:
    response = client.post("/api/v1/probe", json=context(user_id="rjha"), headers=auth())

    assert response.status_code == 200
    assert response.json()["user_id"] == "RJHA"


def test_different_tenant_in_the_body_is_403(client: TestClient) -> None:
    response = client.post("/api/v1/probe", json=context(tenant_id="BTDK"), headers=auth())

    assert response.status_code == 403
    assert response.json()["title"] == "Forbidden"


def test_tenant_is_compared_exactly(client: TestClient) -> None:
    response = client.post("/api/v1/probe", json=context(tenant_id="stuk"), headers=auth())

    assert response.status_code == 403


# --- one tenant per installation (expert ruling X50): ServiceIdentity:TenantId is STUK here -----


def test_a_valid_token_for_another_tenant_is_403(client: TestClient) -> None:
    response = client.post(
        "/api/v1/probe", json=context(tenant_id="BTDK"), headers=auth(make_token(tenant_id="BTDK"))
    )

    assert response.status_code == 403
    assert response.json()["type"] == "about:blank"
    assert response.json()["title"] == "Forbidden"


def test_the_installation_tenant_is_compared_exactly(client: TestClient) -> None:
    response = client.post(
        "/api/v1/probe", json=context(tenant_id="stuk"), headers=auth(make_token(tenant_id="stuk"))
    )

    assert response.status_code == 403


def test_a_missing_context_field_is_400_before_the_installation_tenant_check(
    client: TestClient,
) -> None:
    body = context(tenant_id="BTDK")
    del body["branch_code"]

    response = client.post("/api/v1/probe", json=body, headers=auth(make_token(tenant_id="BTDK")))

    assert response.status_code == 400


def test_different_user_in_the_body_is_403(client: TestClient) -> None:
    response = client.post("/api/v1/probe", json=context(user_id="SOMEONE"), headers=auth())

    assert response.status_code == 403


@pytest.mark.parametrize(
    "missing",
    [
        "tenant_id",
        "company_code",
        "branch_code",
        "user_id",
        "browser_locale",
        "browser_timezone",
        "ip_address",
    ],
)
def test_each_missing_context_field_is_400_naming_it(client: TestClient, missing: str) -> None:
    body = context()
    del body[missing]

    response = client.post("/api/v1/probe", json=body, headers=auth())

    assert response.status_code == 400
    assert response.json()["errors"] == {missing: [f"{missing} is required."]}


def test_missing_context_field_is_400_even_when_the_tenant_differs(client: TestClient) -> None:
    body = context(tenant_id="BTDK")
    del body["company_code"]

    response = client.post("/api/v1/probe", json=body, headers=auth())

    assert response.status_code == 400


def test_null_ip_address_is_accepted(client: TestClient) -> None:
    response = client.post("/api/v1/probe", json=context(ip_address=None), headers=auth())

    assert response.status_code == 200


def test_unknown_field_is_400_naming_it(client: TestClient) -> None:
    response = client.post("/api/v1/probe", json=context(made_up_field=1), headers=auth())

    assert response.status_code == 400
    body = response.json()
    assert body["title"] == "Validation failed"
    assert body["detail"] == "One or more fields are invalid."
    assert body["errors"] == {"made_up_field": ["made_up_field is not a field of this request."]}


def test_camel_case_field_is_400(client: TestClient) -> None:
    body = context()
    body["tenantId"] = body.pop("tenant_id")

    response = client.post("/api/v1/probe", json=body, headers=auth())

    assert response.status_code == 400
    assert set(response.json()["errors"]) == {"tenant_id", "tenantId"}


def test_query_parameters_are_refused(client: TestClient) -> None:
    response = client.post("/api/v1/probe?page=1", json=context(), headers=auth())

    assert response.status_code == 400
    assert "query" in response.json()["errors"]


def test_body_that_is_not_json_is_400(client: TestClient) -> None:
    response = client.post(
        "/api/v1/probe",
        content=b"{not json",
        headers={**auth(), "Content-Type": "application/json"},
    )

    assert response.status_code == 400
    assert response.json()["errors"] == {"body": ["The request body is not valid JSON."]}


def test_value_in_an_error_is_never_echoed(client: TestClient) -> None:
    response = client.post(
        "/api/v1/probe", json=context(browser_locale="<script>secret</script>"), headers=auth()
    )

    assert response.status_code == 400
    assert "secret" not in response.text
