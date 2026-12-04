"""The model gateway: run register, cost, daily limit, timeout, failure classes, purge trigger."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from pydantic_ai.exceptions import (
    ContentFilterError,
    ModelAuthenticationError,
    ModelConnectionError,
    ModelNotFoundError,
    ModelRateLimitError,
    ModelServerError,
)

from pulseiq_agents.platform.config import Settings
from pulseiq_agents.platform.errors import (
    DailyLimitReachedError,
    ModelCallError,
    ModelKeyRejectedError,
    ModelReplyUnusableError,
    ModelUnavailableError,
)
from pulseiq_agents.platform.ids import new_id
from pulseiq_agents.platform.run_context import ModelCall, ModelResult, RunContext
from pulseiq_agents.platform.services import Services
from tests.fakes import InMemoryRunStore
from tests.models import REPLY_TEXT, ScriptedModel
from tests.support import SettableClock, make_services

CALL = ModelCall(
    ai_agent_code="diagnostics",
    ai_agent_version="1.0.0",
    prompt_version="v1",
    instructions="SYSTEM-PROMPT-MARKER",
    user_prompt="USER-PROMPT-MARKER",
    max_output_tokens=64,
)


def _context(services: Services, **overrides: str) -> RunContext:
    values: dict[str, str] = {
        "tenant_id": "STUK",
        "company_code": "STUK",
        "branch_code": "UK",
        "acting_user": "RJHA",
        "correlation_id": "corr-1",
        "origin": "203.0.113.42",
    }
    values.update(overrides)
    return RunContext(caller_code="api", gateway=services.gateway, **values)  # type: ignore[arg-type]


def _call(services: Services, **overrides: str) -> ModelResult:
    return asyncio.run(services.gateway.call(CALL, _context(services, **overrides)))


def _settings_with(settings: Settings, **model: object) -> Settings:
    return settings.model_copy(update={"model": settings.model.model_copy(update=model)})


def test_success_returns_the_reply_and_records_one_row(settings: Settings) -> None:
    store, model = InMemoryRunStore(), ScriptedModel()
    services = make_services(settings, store=store, model=model)

    result = _call(services)

    assert result.text == REPLY_TEXT
    assert result.input_token_count == 21
    assert result.output_token_count == 3
    # 21 x $4/M + 3 x $20/M = 0.000084 + 0.000060
    assert result.model_cost_amount == Decimal("0.000144")
    assert len(store.rows) == 1
    row = store.rows[0]
    assert row.id == result.run_id
    assert (row.tenant_id, row.company_code, row.branch_code) == ("STUK", "STUK", "UK")
    assert (row.created_by, row.updated_by, row.updated_at) == ("RJHA", "RJHA", "203.0.113.42")
    assert (row.ai_agent_code, row.ai_agent_version, row.prompt_version) == (
        "diagnostics",
        "1.0.0",
        "v1",
    )
    assert (row.model_name, row.caller_code, row.status_code) == (
        "claude-opus-5-5",
        "api",
        "succeeded",
    )
    assert row.failure_class_code is None
    assert (row.model_cost_amount, row.model_cost_currency_code) == (Decimal("0.000144"), "USD")
    assert row.correlation_id == "corr-1"
    assert (row.lock_ver, row.frz_ind) == (0, False)
    assert row.id.version == 7


def test_the_prompt_reaches_the_model(settings: Settings) -> None:
    model = ScriptedModel()

    _call(make_services(settings, model=model))

    sent = repr(model.seen[0])
    assert "SYSTEM-PROMPT-MARKER" in sent
    assert "USER-PROMPT-MARKER" in sent


def test_run_row_never_holds_prompt_or_reply_text(settings: Settings) -> None:
    store = InMemoryRunStore()

    _call(make_services(settings, store=store))

    stored = store.rows[0].model_dump_json()
    for marker in ("SYSTEM-PROMPT-MARKER", "USER-PROMPT-MARKER", REPLY_TEXT):
        assert marker not in stored


# --- daily cost limit ---------------------------------------------------------------------------


def _spent_row(
    store: InMemoryRunStore, services: Services, created_on: datetime, cost: str
) -> None:
    from pulseiq_agents.platform.db.interface import RunRecord

    store.rows.append(
        RunRecord(
            id=new_id(), tenant_id="STUK", company_code="STUK", branch_code="UK",
            ai_agent_code="x", ai_agent_version="1", prompt_version="v1", model_name="m",
            caller_code="job", status_code="succeeded", input_token_count=0, output_token_count=0,
            model_cost_amount=Decimal(cost), model_cost_currency_code="USD", duration_ms=1,
            correlation_id="c", created_by="AICALLPIPE", created_on=created_on,
            updated_by="AICALLPIPE", updated_on=created_on, updated_at="pulseiq-agents",
        )
    )  # fmt: skip


def test_daily_limit_zero_refuses_before_calling_the_model(settings: Settings) -> None:
    store, model = InMemoryRunStore(), ScriptedModel()
    services = make_services(
        _settings_with(settings, daily_cost_limit=Decimal(0)), store=store, model=model
    )

    with pytest.raises(DailyLimitReachedError) as caught:
        _call(services)

    assert model.calls == 0
    assert store.rows == []
    assert caught.value.status == 429
    assert caught.value.type_uri == "urn:nova:pulseiq-agents:daily-limit-reached"
    assert caught.value.failure_class == "limit"


def test_daily_limit_counts_only_the_tenants_day(settings: Settings) -> None:
    # 10:00 London time on a summer day is 09:00 UTC; the tenant's day began at 23:00 UTC.
    clock = SettableClock(datetime(2026, 7, 15, 9, 0, tzinfo=UTC))
    store, model = InMemoryRunStore(), ScriptedModel()
    services = make_services(
        _settings_with(settings, daily_cost_limit=Decimal("1.00")),
        store=store,
        model=model,
        clock=clock,
    )
    _spent_row(store, services, datetime(2026, 7, 14, 22, 59, tzinfo=UTC), "5.00")  # yesterday
    _spent_row(store, services, datetime(2026, 7, 14, 23, 1, tzinfo=UTC), "0.50")  # today

    _call(services)
    assert model.calls == 1

    # Today's total is now 1.00, the limit.
    _spent_row(store, services, datetime(2026, 7, 15, 8, 0, tzinfo=UTC), "0.50")
    with pytest.raises(DailyLimitReachedError) as caught:
        _call(services)
    assert model.calls == 1
    # The tenant's next day begins at 23:00 UTC: 14 hours after 09:00 UTC.
    assert caught.value.headers == {"Retry-After": str(14 * 3600)}


# --- failure classes ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("error", "expected", "failure_class", "status"),
    [
        (
            ModelAuthenticationError("m", "invalid x-api-key"),
            ModelKeyRejectedError,
            "credential",
            503,
        ),
        (ModelServerError("m", "boom"), ModelUnavailableError, "llm_provider", 502),
        (ModelRateLimitError("m", "slow down"), ModelUnavailableError, "llm_provider", 502),
        (ModelConnectionError("m", "reset"), ModelUnavailableError, "llm_provider", 502),
        (ModelNotFoundError("m", "no such model"), ModelReplyUnusableError, "logic", 502),
        (
            ContentFilterError("refused", body=f'"{REPLY_TEXT}"'),
            ModelReplyUnusableError,
            "logic",
            502,
        ),
    ],
)
def test_provider_errors_are_classified_and_recorded(
    settings: Settings,
    error: Exception,
    expected: type[ModelCallError],
    failure_class: str,
    status: int,
) -> None:
    store = InMemoryRunStore()
    services = make_services(settings, store=store, model=ScriptedModel(error=error))

    with pytest.raises(expected) as caught:
        _call(services)

    assert caught.value.failure_class == failure_class
    assert caught.value.status == status
    assert store.rows[0].status_code == "failed"
    assert store.rows[0].failure_class_code == failure_class


def test_model_timeout_is_classified_llm_provider(settings: Settings) -> None:
    store = InMemoryRunStore()
    services = make_services(
        _settings_with(settings, timeout_seconds=0.2),
        store=store,
        model=ScriptedModel(delay_seconds=5),
    )

    with pytest.raises(ModelUnavailableError):
        _call(services)

    assert store.rows[0].failure_class_code == "llm_provider"
    assert store.rows[0].duration_ms < 2000


@pytest.mark.parametrize(
    ("model", "reason"),
    [
        (ScriptedModel(finish_reason="content_filter", reply="I can't help with that."), "refusal"),
        (ScriptedModel(finish_reason="length", reply="Partial"), "cut off"),
        (ScriptedModel(reply=""), "empty"),
        (ScriptedModel(reply="   "), "blank"),
    ],
)
def test_refused_cut_off_or_empty_reply_is_a_failure_never_a_result(
    settings: Settings, model: ScriptedModel, reason: str
) -> None:
    store = InMemoryRunStore()
    services = make_services(settings, store=store, model=model)

    with pytest.raises(ModelReplyUnusableError):
        _call(services)

    assert store.rows[0].failure_class_code == "logic", reason
    assert store.rows[0].input_token_count == 21  # what was billed is still recorded


def test_key_rejected_error_says_so_plainly() -> None:
    assert "model key" in ModelKeyRejectedError.detail
    assert ModelKeyRejectedError.type_uri == "urn:nova:pulseiq-agents:model-key-rejected"


# --- purge trigger ------------------------------------------------------------------------------


def test_a_written_row_starts_the_purge_at_most_once_a_day(settings: Settings) -> None:
    clock = SettableClock()
    store = InMemoryRunStore()
    services = make_services(settings, store=store, clock=clock)
    _spent_row(store, services, clock.now - timedelta(days=401), "0")

    _call(services)
    services.purger.wait(5)
    assert all(row.created_on > clock.now - timedelta(days=400) for row in store.rows)

    _spent_row(store, services, clock.now - timedelta(days=401), "0")
    _call(services)
    services.purger.wait(5)
    assert any(row.created_on < clock.now - timedelta(days=400) for row in store.rows)  # not yet

    clock.advance(timedelta(hours=24))
    _call(services)
    services.purger.wait(5)
    assert all(row.created_on > clock.now - timedelta(days=400) for row in store.rows)
