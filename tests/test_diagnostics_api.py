"""The model check through the real application: the automated side of card checks 7 to 13."""

from __future__ import annotations

from collections.abc import Iterator
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic_ai.exceptions import ModelAuthenticationError

from pulseiq_agents.api.app import create_app
from pulseiq_agents.platform.config import Settings, load_settings
from tests.conftest import settings_document, write_settings
from tests.fakes import InMemoryRunStore
from tests.models import ScriptedModel
from tests.support import make_services, make_token

PATH = "/api/v1/diagnostics/model-check"


def context(**overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "tenant_id": "STUK",
        "company_code": "STUK",
        "branch_code": "UK",
        "user_id": "rjha",  # the token says RJHA: the row must say RJHA
        "browser_locale": "en-GB",
        "browser_timezone": "Europe/London",
        "ip_address": "203.0.113.42",
    }
    body.update(overrides)
    return body


@pytest.fixture
def store() -> InMemoryRunStore:
    return InMemoryRunStore()


@pytest.fixture
def model() -> ScriptedModel:
    return ScriptedModel()


def _client(settings: Settings, store: InMemoryRunStore, model: ScriptedModel) -> TestClient:
    return TestClient(create_app(make_services(settings, store=store, model=model)))


@pytest.fixture
def client(
    settings: Settings, store: InMemoryRunStore, model: ScriptedModel
) -> Iterator[TestClient]:
    with _client(settings, store, model) as test_client:
        yield test_client


def auth(**claims: Any) -> dict[str, str]:
    return {"Authorization": f"Bearer {make_token(**claims)}", "X-Correlation-ID": "corr-check-8"}


def test_model_check_returns_model_time_tokens_and_cost(client: TestClient) -> None:
    response = client.post(PATH, json=context(), headers=auth())

    assert response.status_code == 200
    assert response.headers["X-Correlation-ID"] == "corr-check-8"
    body = response.json()
    assert body == {
        "model_name": "claude-opus-5-5",
        "duration_ms": body["duration_ms"],
        "input_token_count": 21,
        "output_token_count": 3,
        "model_cost_amount": 0.000144,
        "model_cost_currency_code": "USD",
    }
    assert isinstance(body["duration_ms"], int)


def test_run_row_user_and_tenant_come_from_the_token_not_the_body(
    client: TestClient, store: InMemoryRunStore
) -> None:
    """Self-verify line: the user and tenant written to the run register come from the token."""
    response = client.post(
        PATH, json=context(user_id="rjha"), headers=auth(sub="RJHA", tenant_id="STUK")
    )

    assert response.status_code == 200
    row = store.rows[0]
    assert row.created_by == "RJHA"  # the token's user, not the body's "rjha"
    assert row.updated_by == "RJHA"
    assert row.tenant_id == "STUK"
    assert (row.company_code, row.branch_code) == ("STUK", "UK")  # these come from the body
    assert row.updated_at == "203.0.113.42"
    assert row.caller_code == "api"
    assert (row.ai_agent_code, row.ai_agent_version, row.prompt_version) == (
        "diagnostics",
        "1.0.0",
        "v1",
    )
    assert row.correlation_id == "corr-check-8"
    assert row.model_cost_amount == Decimal("0.000144")


def test_null_ip_address_writes_the_service_name(
    client: TestClient, store: InMemoryRunStore
) -> None:
    client.post(PATH, json=context(ip_address=None), headers=auth())

    assert store.rows[0].updated_at == "pulseiq-agents"


def test_no_token_is_401_and_no_model_call(client: TestClient, model: ScriptedModel) -> None:
    response = client.post(PATH, json=context())

    assert response.status_code == 401
    assert response.json()["correlation_id"]
    assert model.calls == 0


def test_different_tenant_in_the_body_is_403_and_no_model_call(
    client: TestClient, model: ScriptedModel, store: InMemoryRunStore
) -> None:
    response = client.post(PATH, json=context(tenant_id="BTDK"), headers=auth())

    assert response.status_code == 403
    assert model.calls == 0
    assert store.rows == []


def test_a_valid_token_for_another_tenant_is_403_with_no_model_call_and_no_row(
    client: TestClient, model: ScriptedModel, store: InMemoryRunStore
) -> None:
    response = client.post(PATH, json=context(tenant_id="BTDK"), headers=auth(tenant_id="BTDK"))

    assert response.status_code == 403
    assert response.json()["type"] == "about:blank"
    assert model.calls == 0
    assert store.rows == []


def test_the_installation_tenant_comes_from_service_identity(
    tmp_path: Path, store: InMemoryRunStore, model: ScriptedModel
) -> None:
    document = settings_document(
        ServiceIdentity={"TenantId": "BTDK", "CompanyCode": "BTDK", "BranchCode": "DK"}
    )
    settings = load_settings(write_settings(tmp_path, document), {})
    with _client(settings, store, model) as client:
        theirs = client.post(PATH, json=context(tenant_id="BTDK"), headers=auth(tenant_id="BTDK"))
        stuk = client.post(PATH, json=context(), headers=auth())

    assert theirs.status_code == 200
    assert [row.tenant_id for row in store.rows] == ["BTDK"]
    assert stuk.status_code == 403
    assert model.calls == 1


def test_made_up_field_is_400_naming_it(client: TestClient, model: ScriptedModel) -> None:
    response = client.post(PATH, json=context(made_up=True), headers=auth())

    assert response.status_code == 400
    assert response.json()["errors"] == {"made_up": ["made_up is not a field of this request."]}
    assert model.calls == 0


def test_daily_limit_zero_is_refused_clearly_and_the_service_stays_up(
    settings: Settings, store: InMemoryRunStore, model: ScriptedModel
) -> None:
    capped = settings.model_copy(
        update={"model": settings.model.model_copy(update={"daily_cost_limit": Decimal(0)})}
    )
    with _client(capped, store, model) as client:
        response = client.post(PATH, json=context(), headers=auth())
        health = client.get("/health")

    assert response.status_code == 429
    body = response.json()
    assert body["type"] == "urn:nova:pulseiq-agents:daily-limit-reached"
    assert body["title"] == "Daily AI limit reached"
    assert "no AI call was made" in body["detail"]
    assert body["correlation_id"] == "corr-check-8"
    assert int(response.headers["Retry-After"]) > 0
    assert model.calls == 0
    assert store.rows == []
    assert health.status_code == 200


def test_rejected_model_key_says_so_and_restoring_it_restores_the_check(
    client: TestClient, model: ScriptedModel, store: InMemoryRunStore
) -> None:
    model.error = ModelAuthenticationError("claude-opus-5-5", "invalid x-api-key")

    rejected = client.post(PATH, json=context(), headers=auth())

    assert rejected.status_code == 503
    body = rejected.json()
    assert body["type"] == "urn:nova:pulseiq-agents:model-key-rejected"
    assert body["title"] == "AI model key rejected"
    assert "invalid x-api-key" not in rejected.text  # never the provider's own message
    assert store.rows[0].failure_class_code == "credential"

    model.error = None
    restored = client.post(PATH, json=context(), headers=auth())

    assert restored.status_code == 200


def test_unusable_reply_is_502(client: TestClient, model: ScriptedModel) -> None:
    model.finish_reason = "content_filter"

    response = client.post(PATH, json=context(), headers=auth())

    assert response.status_code == 502
    assert response.json()["type"] == "urn:nova:pulseiq-agents:model-reply-unusable"
