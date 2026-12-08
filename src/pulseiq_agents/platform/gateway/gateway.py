"""The model gateway: the only route to any model, and the only module that imports PydanticAI or a
provider library.

For every call it:

1. refuses before calling the model when today's cost (the tenant's day, ``Tenant:TimeZoneId``)
   has reached ``Model:DailyCostLimit``. Calls already in flight can take the total past the limit;
   that overshoot is accepted (expert reply Q21);
2. calls the configured model with a timeout of ``Model:TimeoutSeconds``;
3. treats a refusal, a cut-off reply or an empty reply as a failure, never as a result;
4. works out the cost from the token counts and ``Model:Prices``;
5. writes one row to ``pulseiq_agents_run``, whether the call succeeded or failed;
6. classifies every failure as ``llm_provider``, ``credential``, ``limit`` or ``logic``.

Privacy: prompt text and model replies are never logged, traced or stored. A provider error is
logged by type only, because some errors quote the reply (``UnexpectedModelBehavior.body``).

Which provider is used is configuration (``Model:Provider``); only ``anthropic`` exists today.
Adding one means a new branch in :func:`build_model`, here and nowhere else.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from datetime import timedelta
from decimal import Decimal

from opentelemetry import trace
from opentelemetry.trace import SpanKind, Status, StatusCode
from pydantic_ai.direct import model_request
from pydantic_ai.exceptions import (
    AgentRunError,
    ModelAPIError,
    ModelAuthenticationError,
    ModelRequestRejectedError,
    UnexpectedModelBehavior,
    UserError,
)
from pydantic_ai.messages import ModelRequest, ModelResponse, UserPromptPart
from pydantic_ai.models import Model
from pydantic_ai.models.anthropic import AnthropicModel
from pydantic_ai.providers.anthropic import AnthropicProvider
from pydantic_ai.settings import ModelSettings as RequestSettings

from pulseiq_agents.platform import telemetry_attributes as attr
from pulseiq_agents.platform.clock import Clock, start_of_tenant_day
from pulseiq_agents.platform.config import ModelSettings, TenantSettings
from pulseiq_agents.platform.db.interface import RunRecord
from pulseiq_agents.platform.db.register import RunRegister
from pulseiq_agents.platform.errors import (
    DailyLimitReachedError,
    ModelCallError,
    ModelKeyRejectedError,
    ModelReplyUnusableError,
    ModelUnavailableError,
)
from pulseiq_agents.platform.gateway.pricing import CURRENCY_CODE, call_cost
from pulseiq_agents.platform.ids import new_id
from pulseiq_agents.platform.logs import error_fields
from pulseiq_agents.platform.purge import RetentionPurger
from pulseiq_agents.platform.run_context import ModelCall, ModelResult, RunContext

_log = logging.getLogger(__name__)

_UNUSABLE_FINISH_REASONS = {"length", "content_filter", "error"}
"""PydanticAI's provider-neutral finish reasons that mean the reply cannot be used. For Anthropic,
``max_tokens`` maps to ``length`` and ``refusal`` to ``content_filter``
(``pydantic_ai/models/anthropic/_response.py``)."""


def build_model(settings: ModelSettings, api_key: str) -> Model:
    """The PydanticAI model for the configured provider. The only place a provider is named."""
    if settings.provider == "anthropic":
        return AnthropicModel(settings.name, provider=AnthropicProvider(api_key=api_key))
    raise ValueError(f"unsupported model provider '{settings.provider}'")


def classify(error: BaseException) -> ModelCallError:
    """The classified error for a failure raised while calling the model."""
    if isinstance(error, ModelAuthenticationError):
        return ModelKeyRejectedError(f"provider rejected the model key: {type(error).__name__}")
    if isinstance(error, UnexpectedModelBehavior):  # includes refusals (ContentFilterError)
        return ModelReplyUnusableError(f"model reply unusable: {type(error).__name__}")
    if isinstance(error, ModelRequestRejectedError):  # bad request, unknown model, context window
        return ModelReplyUnusableError(f"provider rejected the request: {type(error).__name__}")
    if isinstance(error, (ModelAPIError, TimeoutError)):
        return ModelUnavailableError(f"model unavailable: {type(error).__name__}")
    return ModelReplyUnusableError(f"model call failed: {type(error).__name__}")


class ModelGateway:
    """See the module docstring."""

    def __init__(
        self,
        settings: ModelSettings,
        tenant: TenantSettings,
        model: Model,
        register: RunRegister,
        purger: RetentionPurger,
        tracer: trace.Tracer,
        clock: Clock,
        monotonic: Callable[[], float] = time.perf_counter,
    ) -> None:
        self._settings = settings
        self._tenant = tenant
        self._model = model
        self._register = register
        self._purger = purger
        self._tracer = tracer
        self._clock = clock
        self._monotonic = monotonic

    async def call(self, call: ModelCall, context: RunContext) -> ModelResult:
        await self._refuse_if_daily_limit_reached(call, context)
        with self._tracer.start_as_current_span(
            f"{attr.GEN_AI_OPERATION_CHAT} {self._settings.name}",
            kind=SpanKind.CLIENT,
            # An exception's stack trace would carry the provider error, which can quote the
            # reply. The error type is recorded as an attribute instead.
            record_exception=False,
            attributes={
                attr.GEN_AI_OPERATION_NAME: attr.GEN_AI_OPERATION_CHAT,
                attr.GEN_AI_PROVIDER_NAME: self._settings.provider,
                attr.GEN_AI_REQUEST_MODEL: self._settings.name,
                attr.GEN_AI_REQUEST_MAX_TOKENS: call.max_output_tokens,
                attr.PULSEIQ_AGENT_CODE: call.ai_agent_code,
                attr.PULSEIQ_AGENT_VERSION: call.ai_agent_version,
                attr.PULSEIQ_PROMPT_VERSION: call.prompt_version,
                attr.PULSEIQ_CALLER_CODE: context.caller_code,
                attr.PULSEIQ_CORRELATION_ID: context.correlation_id,
            },
        ) as span:
            started = self._monotonic()
            response: ModelResponse | None = None
            failure: ModelCallError | None = None
            cause: BaseException | None = None
            text = ""
            try:
                async with asyncio.timeout(self._settings.timeout_seconds):
                    response = await model_request(
                        self._model,
                        [
                            ModelRequest(
                                parts=[UserPromptPart(call.user_prompt)],
                                instructions=call.instructions,
                            )
                        ],
                        model_settings=self._request_settings(call),
                        instrument=False,  # PydanticAI's own tracing would record message content
                    )
                text = self._usable_text(response)
            except ModelCallError as error:
                failure = error
            except Exception as error:  # noqa: BLE001 - every failure is classified, by contract
                failure, cause = classify(error), error
                self._log_cause(error)
            duration_ms = round((self._monotonic() - started) * 1000)

            input_tokens = response.usage.input_tokens if response is not None else 0
            output_tokens = response.usage.output_tokens if response is not None else 0
            cost = call_cost(self._settings.price(), input_tokens, output_tokens)
            record = self._record(
                call, context, failure, input_tokens, output_tokens, cost, duration_ms
            )
            span.set_attributes(
                {
                    attr.GEN_AI_USAGE_INPUT_TOKENS: input_tokens,
                    attr.GEN_AI_USAGE_OUTPUT_TOKENS: output_tokens,
                    attr.PULSEIQ_COST_USD: float(cost),
                    attr.PULSEIQ_DURATION_MS: duration_ms,
                }
            )
            if response is not None:
                span.set_attribute(
                    attr.GEN_AI_RESPONSE_MODEL, response.model_name or self._settings.name
                )
                if response.finish_reason is not None:
                    span.set_attribute(
                        attr.GEN_AI_RESPONSE_FINISH_REASONS, [response.finish_reason]
                    )
            if failure is not None:
                span.set_attribute(attr.PULSEIQ_FAILURE_CLASS, failure.failure_class)
                span.set_attribute(attr.ERROR_TYPE, type(cause or failure).__name__)
                span.set_status(Status(StatusCode.ERROR))

            await self._register.insert(record)  # a failure here propagates: no unrecorded calls
            self._purger.start_if_due()
            _log.info(
                "Model call %s",
                record.status_code,
                extra={
                    "run_id": str(record.id),
                    "ai_agent_code": call.ai_agent_code,
                    "model_name": record.model_name,
                    "caller_code": context.caller_code,
                    "failure_class_code": record.failure_class_code,
                    "input_token_count": input_tokens,
                    "output_token_count": output_tokens,
                    "model_cost_amount": str(cost),
                    "duration_ms": duration_ms,
                    "prompt_characters": len(call.instructions) + len(call.user_prompt),
                    "reply_characters": len(text),
                },
            )
            if failure is not None:
                raise failure from cause
            return ModelResult(
                run_id=record.id,
                text=text,
                model_name=record.model_name,
                input_token_count=input_tokens,
                output_token_count=output_tokens,
                model_cost_amount=cost,
                model_cost_currency_code=CURRENCY_CODE,
                duration_ms=duration_ms,
            )

    async def refuse_if_daily_limit_reached(self, ai_agent_code: str, context: RunContext) -> None:
        """The daily-limit check that :meth:`call` makes first, for work that must refuse before
        it starts (Summarise now answers 429 before it claims anything). No model call."""
        check = ModelCall(
            ai_agent_code=ai_agent_code,
            ai_agent_version="",
            prompt_version="",
            instructions="",
            user_prompt="",
            max_output_tokens=1,
        )
        await self._refuse_if_daily_limit_reached(check, context)

    async def _refuse_if_daily_limit_reached(self, call: ModelCall, context: RunContext) -> None:
        day_start = start_of_tenant_day(self._clock(), self._tenant.time_zone_id)
        spent = await self._register.cost_since(day_start)
        if spent >= self._settings.daily_cost_limit:
            _log.warning(
                "Model call refused: daily cost limit reached; no model call made",
                extra={
                    "ai_agent_code": call.ai_agent_code,
                    "caller_code": context.caller_code,
                    "spent_today_usd": str(spent),
                    "daily_cost_limit_usd": str(self._settings.daily_cost_limit),
                },
            )
            # A tenant day is 23 to 25 hours long, so 26 hours after today began is tomorrow.
            next_day = start_of_tenant_day(
                day_start + timedelta(hours=26), self._tenant.time_zone_id
            )
            retry_after = max(1, int((next_day - self._clock()).total_seconds()))
            raise DailyLimitReachedError(
                f"daily cost limit reached: spent {spent} of {self._settings.daily_cost_limit}",
                headers={"Retry-After": str(retry_after)},
            )

    def _request_settings(self, call: ModelCall) -> RequestSettings:
        settings: RequestSettings = {"max_tokens": call.max_output_tokens}
        if call.effort is not None:
            settings["thinking"] = call.effort
        return settings

    @staticmethod
    def _usable_text(response: ModelResponse) -> str:
        if response.finish_reason in _UNUSABLE_FINISH_REASONS:
            raise ModelReplyUnusableError(f"model finished with '{response.finish_reason}'")
        text = response.text
        if text is None or not text.strip():
            raise ModelReplyUnusableError("model reply has no text")
        return text

    @staticmethod
    def _log_cause(error: Exception) -> None:
        """Log a failure by type, and for an unexpected one also where it was raised.

        Never the message or a traceback: the message of a provider error can quote the reply,
        and an unexpected error's can quote its input (a validation error prints the value).
        """
        if isinstance(error, (AgentRunError, UserError, TimeoutError)):
            _log.warning("Model call failed", extra={"error_type": type(error).__name__})
            return
        _log.error("Model call failed unexpectedly", extra=error_fields(error))

    def _record(
        self,
        call: ModelCall,
        context: RunContext,
        failure: ModelCallError | None,
        input_tokens: int,
        output_tokens: int,
        cost: Decimal,
        duration_ms: int,
    ) -> RunRecord:
        now = self._clock()
        return RunRecord(
            id=new_id(),
            tenant_id=context.tenant_id,
            company_code=context.company_code,
            branch_code=context.branch_code,
            ai_agent_code=call.ai_agent_code,
            ai_agent_version=call.ai_agent_version,
            prompt_version=call.prompt_version,
            model_name=self._settings.name,
            caller_code=context.caller_code,
            status_code="failed" if failure is not None else "succeeded",
            failure_class_code=failure.failure_class if failure is not None else None,
            input_token_count=input_tokens,
            output_token_count=output_tokens,
            model_cost_amount=cost,
            model_cost_currency_code=CURRENCY_CODE,
            duration_ms=duration_ms,
            correlation_id=context.correlation_id,
            created_by=context.acting_user,
            created_on=now,
            updated_by=context.acting_user,
            updated_on=now,
            updated_at=context.origin,
        )
