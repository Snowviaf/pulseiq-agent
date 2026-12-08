"""The five ``call-summary`` operations: the My calls screen (contract 0.2.0, technical notes v0.4).

* ``callSummaryConfig``    settings only.
* ``callSummaryCallsList`` CRM read 1 for the whole range, this service's rows for those ids in one
  query, merged; counts over the whole range; then the status filter, newest first, a page.
* ``callSummaryGet``       CRM read 2 (it records the view and enforces own calls), the row, both.
* ``callSummaryStatus``    this service's own row only: no CRM call, no text, no view-log row (X58).
* ``callSummarySummarise`` token life, daily limit, CRM read 2, claim, 202, then the work on the
  app's own task set (X71).

Every route depends on ``caller`` (401, 400, 403 first). With ``CallSummary:SummariesEnabled``
false, every operation but the config answers 404 (X66). CRM's failures are mapped in one place,
:func:`_from_crm` (X67). Client words (the transcript, the summary) appear only in the 200 bodies
of ``callSummaryGet`` and, for the headline, ``callSummaryCallsList``: never in a log line.
"""

from __future__ import annotations

import math
from collections.abc import Awaitable
from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field, PlainSerializer
from pydantic.json_schema import SkipJsonSchema

from pulseiq_agents.agents.call_summary import DEFINITION, CallSummaryInput, workflow
from pulseiq_agents.agents.call_summary import presentation as wire
from pulseiq_agents.agents.call_summary.models import date_part
from pulseiq_agents.api.background import BackgroundSummaries
from pulseiq_agents.api.poll_record import PollRecord
from pulseiq_agents.api.request_context import RequestContext
from pulseiq_agents.api.security import Caller, services_of
from pulseiq_agents.platform.auth.tokens import Principal, require_remaining_lifetime
from pulseiq_agents.platform.config import SERVICE_NAME, CallSummarySettings
from pulseiq_agents.platform.crm import (
    CrmCaller,
    CrmClient,
    CrmNotFoundError,
    CrmRangeRefusedError,
    CrmTokenRefusedError,
    CrmTooManyRequestsError,
    CrmUnavailableError,
    MyCall,
)
from pulseiq_agents.platform.db.interface import ClaimResult, SummaryRecord
from pulseiq_agents.platform.errors import (
    CallsUnavailableError,
    FieldsInvalidError,
    NotFoundError,
    NotSignedInError,
    SummaryNotStartableError,
    TooManyRequestsError,
)
from pulseiq_agents.platform.run_context import RunContext
from pulseiq_agents.platform.services import Services

router = APIRouter(tags=["call-summary"])

CRM_RETRY_AFTER_DEFAULT_SECONDS = 30
"""Sent when CRM answers 429 without a usable ``Retry-After`` (the contract requires one)."""
_UPDATED_AT_WIDTH = 50


# --- Wire models ---------------------------------------------------------------------------------

UtcTimestamp = Annotated[
    datetime,
    PlainSerializer(
        lambda value: value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"), return_type=str
    ),
]
"""``NovaUtcTimestamp``: always UTC, always ``Z``."""


class _Closed(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ConfigRequest(RequestContext):
    """Only the seven RequestContext fields."""


class CallsListRequest(RequestContext):
    page_number: int = Field(default=1, ge=1)
    page_size: int | SkipJsonSchema[None] = Field(default=None, ge=1, le=500)
    """Absent means ``default_page_size``."""
    from_date: date
    to_date: date
    summary_status_code: str | None = None


class CallRequest(RequestContext):
    transcript_id: UUID


class CallSummaryConfig(_Closed):
    summaries_enabled: bool
    default_range_days: int
    max_range_days: int
    default_page_size: int
    in_progress_refresh_seconds: int


class StatusCount(_Closed):
    summary_status_code: str
    call_count: int


class CallRow(_Closed):
    transcript_id: UUID
    call_id: str
    called_on: str
    direction: str
    duration_seconds: int
    client_display_name: str | None
    client_number: str | None
    summary_status_code: str
    can_summarise_ind: bool
    headline: str | None
    warning_count: int


class CallsPage(_Closed):
    total_rows: int
    page_number: int
    total_pages: int
    consultant_linked: bool
    transcripts_enabled: bool
    counts: list[StatusCount]
    rows: list[CallRow]


class Evidence(_Closed):
    quote_text: str
    start_offset: int
    end_offset: int


class SummaryItem(_Closed):
    text: str
    low_confidence_ind: bool
    owner_code: str | None
    evidence: list[Evidence]


class SummarySection(_Closed):
    section_code: str
    section_title: str
    state_code: str
    items: list[SummaryItem]


class SummaryWarning(_Closed):
    warning_code: str
    section_code: str | None
    message: str


class SummaryRun(_Closed):
    summarised_on: UtcTimestamp
    caller_code: str
    ai_agent_version: str
    prompt_version: str | None
    model_name: str | None


class CallSummary(_Closed):
    lock_ver: int
    headline: str
    sections: list[SummarySection]
    warnings: list[SummaryWarning]
    run: SummaryRun


class SummaryFailure(_Closed):
    failure_class_code: str
    message: str
    failed_on: UtcTimestamp


class Transcript(_Closed):
    transcript_status_code: str
    language_code: str | None
    transcribed_on: str | None
    word_count: int | None
    body: str | None


class CallDetail(_Closed):
    transcript_id: UUID
    call_id: str
    called_on: str
    direction: str
    duration_seconds: int
    client_display_name: str | None
    client_number: str | None
    summary_status_code: str
    can_summarise_ind: bool
    summary: CallSummary | None
    failure: SummaryFailure | None
    transcript: Transcript


class CallSummaryStatus(_Closed):
    transcript_id: UUID
    summary_status_code: str
    can_summarise_ind: bool


class SummariseAccepted(_Closed):
    transcript_id: UUID
    summary_status_code: Literal["summarising"]
    can_summarise_ind: bool


def _problem(description: str) -> dict[str, Any]:
    return {
        "description": description,
        "content": {
            "application/problem+json": {"schema": {"$ref": "#/components/schemas/ProblemDetails"}}
        },
    }


_COMMON: dict[int | str, dict[str, Any]] = {
    400: _problem("A request field is missing, malformed or not part of this request."),
    401: _problem("No sign-in token, or the token is not valid."),
    403: _problem("The token is for another tenant, or tenant_id or user_id is not the token's."),
    429: _problem("Too many requests."),
    500: _problem("Unexpected error."),
}
_NOT_FOUND: dict[int | str, dict[str, Any]] = {
    404: _problem("Not one of your calls, no such call, or summaries are switched off.")
}
_CRM: dict[int | str, dict[str, Any]] = {
    502: _problem("Nova.CRM.Api could not be reached, timed out or failed.")
}


# --- Helpers -------------------------------------------------------------------------------------


def _settings(services: Services) -> CallSummarySettings:
    return services.settings.call_summary


def _require_enabled(services: Services) -> CrmClient:
    """404 on every operation but the config while summaries are off (X66)."""
    if not _settings(services).summaries_enabled or services.crm is None:
        raise NotFoundError("call summaries are switched off")
    return services.crm


def _require_branch(body: RequestContext) -> None:
    """CRM's transcript read records the branch, so a blank one is refused here first."""
    if not body.branch_code.strip():
        raise FieldsInvalidError({"branch_code": ["branch_code is required for this request."]})


def _bearer(request: Request) -> str:
    """The token exactly as received, to forward to Nova.CRM.Api (X68). ``caller`` has already
    validated it."""
    scheme, _, token = request.headers.get("Authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise NotSignedInError("no bearer token", token_sent=False)
    return token.strip()


def _crm_caller(request: Request, body: RequestContext) -> CrmCaller:
    return CrmCaller(
        token=_bearer(request),
        tenant_id=body.tenant_id,
        company_code=body.company_code,
        branch_code=body.branch_code,
        user_id=body.user_id,
        browser_locale=body.browser_locale,
        browser_timezone=body.browser_timezone,
        ip_address=body.ip_address,
        correlation_id=request.state.correlation_id,
    )


async def _from_crm[T](read: Awaitable[T], max_range_days: int) -> T:
    """CRM's answer, or this service's own answer for what went wrong (X67)."""
    try:
        return await read
    except CrmUnavailableError as error:
        raise CallsUnavailableError(f"CRM read failed: {error.reason}") from None
    except CrmTokenRefusedError:
        raise NotSignedInError("CRM refused the forwarded token", token_sent=True) from None
    except CrmTooManyRequestsError as error:
        retry_after = error.retry_after or CRM_RETRY_AFTER_DEFAULT_SECONDS
        raise TooManyRequestsError(retry_after, "CRM answered 429") from None
    except CrmNotFoundError:
        raise NotFoundError("CRM answered 404") from None
    except CrmRangeRefusedError as error:
        message = (
            "This range holds too many calls. Choose a shorter range."
            if error.too_many_calls
            else f"The range may not exceed {max_range_days} days, counting both end days."
        )
        raise FieldsInvalidError({"to_date": [message]}, "CRM refused the date range") from None


def _origin(body: RequestContext) -> str:
    ip = body.ip_address
    return ip if ip and len(ip) <= _UPDATED_AT_WIDTH else SERVICE_NAME


def _facts(call: MyCall) -> dict[str, Any]:
    return {
        "transcript_id": UUID(call.transcript_id),
        "call_id": call.call_id,
        "called_on": call.called_on,
        "direction": call.direction,
        "duration_seconds": call.duration_seconds,
        "client_display_name": call.client_display_name,
        "client_number": call.client_number,
    }


def _summary(row: SummaryRecord, body_text: str | None, titles: dict[str, str]) -> CallSummary:
    stored = wire.relocated(wire.load(row.summary_json or ""), body_text, row.content_hash)
    parts = wire.wire_parts(stored, titles)
    return CallSummary.model_validate(
        {
            **parts,
            "lock_ver": row.lock_ver,
            "run": {
                "summarised_on": row.summarised_on or row.updated_on,
                "caller_code": row.caller_code,
                "ai_agent_version": row.ai_agent_version or DEFINITION.version,
                "prompt_version": row.prompt_version,
                "model_name": row.model_name,
            },
        }
    )


def _state(request: Request) -> tuple[BackgroundSummaries, PollRecord]:
    return request.app.state.background_summaries, request.app.state.poll_record


# --- Operations ----------------------------------------------------------------------------------


@router.post(
    "/api/v1/call-summary/config",
    operation_id="callSummaryConfig",
    summary="Get the My calls screen's settings",
    response_model=CallSummaryConfig,
    responses=_COMMON,
)
async def config(body: ConfigRequest, principal: Caller, request: Request) -> CallSummaryConfig:
    del body, principal
    settings = _settings(services_of(request))
    return CallSummaryConfig(
        summaries_enabled=settings.summaries_enabled,
        default_range_days=settings.default_range_days,
        max_range_days=settings.max_range_days,
        default_page_size=settings.default_page_size,
        in_progress_refresh_seconds=settings.in_progress_refresh_seconds,
    )


@router.post(
    "/api/v1/call-summary/calls",
    operation_id="callSummaryCallsList",
    summary="List my transcribed calls with the state of each summary",
    response_model=CallsPage,
    responses={**_COMMON, **_NOT_FOUND, **_CRM},
)
async def calls_list(body: CallsListRequest, principal: Caller, request: Request) -> CallsPage:
    services = services_of(request)
    crm = _require_enabled(services)
    settings = _settings(services)
    problems: dict[str, list[str]] = {}
    days = (body.to_date - body.from_date).days + 1
    if days < 1:
        problems["to_date"] = ["to_date must be on or after from_date."]
    elif days > settings.max_range_days:
        problems["to_date"] = [
            f"The range may not exceed {settings.max_range_days} days, counting both end days."
        ]
    wanted = body.summary_status_code
    if wanted is not None and wanted not in workflow.WIRE_STATUSES:
        problems["summary_status_code"] = ["Use one of: pending, summarising, ready, failed."]
    if problems:
        raise FieldsInvalidError(problems)

    my_calls = await _from_crm(
        crm.my_calls(_crm_caller(request, body), body.from_date, body.to_date),
        settings.max_range_days,
    )
    ids = [UUID(call.transcript_id) for call in my_calls.calls]
    states = {
        s.transcript_id: s for s in await services.summary_register.states(principal.tenant_id, ids)
    }
    now = services.clock()
    timeout = timedelta(minutes=settings.claim_timeout_minutes)
    rows: list[CallRow] = []
    for call in my_calls.calls:
        state = states.get(UUID(call.transcript_id))
        status, can_summarise = workflow.wire_status(state, now, timeout)
        ready = status == "ready" and state is not None
        rows.append(
            CallRow(
                **_facts(call),
                summary_status_code=status,
                can_summarise_ind=can_summarise,
                headline=state.headline if ready and state is not None else None,
                warning_count=state.warning_count if ready and state is not None else 0,
            )
        )
    rows.sort(key=lambda row: str(row.transcript_id))
    rows.sort(key=lambda row: row.called_on, reverse=True)
    counts = [
        StatusCount(
            summary_status_code=code,
            call_count=sum(1 for row in rows if row.summary_status_code == code),
        )
        for code in workflow.WIRE_STATUSES
    ]
    shown = [row for row in rows if wanted is None or row.summary_status_code == wanted]
    page_size = body.page_size or settings.default_page_size
    start = (body.page_number - 1) * page_size
    return CallsPage(
        total_rows=len(shown),
        page_number=body.page_number,
        total_pages=math.ceil(len(shown) / page_size),
        consultant_linked=my_calls.consultant_linked,
        transcripts_enabled=my_calls.transcripts_enabled,
        counts=counts,
        rows=shown[start : start + page_size],
    )


@router.post(
    "/api/v1/call-summary/calls/detail",
    operation_id="callSummaryGet",
    summary="Get one call with its summary, evidence and transcript",
    response_model=CallDetail,
    responses={**_COMMON, **_NOT_FOUND, **_CRM},
)
async def call_detail(body: CallRequest, principal: Caller, request: Request) -> CallDetail:
    services = services_of(request)
    crm = _require_enabled(services)
    _require_branch(body)
    settings = _settings(services)
    transcript = await _from_crm(
        crm.my_call_transcript(_crm_caller(request, body), str(body.transcript_id)),
        settings.max_range_days,
    )
    row = await services.summary_register.get(principal.tenant_id, body.transcript_id)
    status, can_summarise = workflow.wire_status(
        row, services.clock(), timedelta(minutes=settings.claim_timeout_minutes)
    )
    available = transcript.transcript_status == "available"
    summary = None
    if status == "ready" and row is not None and row.summary_json is not None:
        summary = _summary(row, transcript.body if available else None, settings.section_titles)
    failure = None
    if status == "failed" and row is not None:
        failure = SummaryFailure(
            failure_class_code=row.failure_class_code or "logic",
            message=workflow.failure_message(row.failure_message_code),
            failed_on=row.updated_on,
        )
    _, poll_record = _state(request)
    poll_record.allow(principal.user_id, body.transcript_id)
    return CallDetail(
        **{**_facts(transcript.call), "transcript_id": body.transcript_id},
        summary_status_code=status,
        can_summarise_ind=can_summarise and available,
        summary=summary,
        failure=failure,
        transcript=Transcript(
            transcript_status_code=transcript.transcript_status,
            language_code=transcript.language_code,
            transcribed_on=transcript.transcribed_on,
            word_count=transcript.word_count,
            body=transcript.body if available else None,
        ),
    )


@router.post(
    "/api/v1/call-summary/calls/status",
    operation_id="callSummaryStatus",
    summary="Check where the summary of one open call stands",
    response_model=CallSummaryStatus,
    responses={**_COMMON, **_NOT_FOUND},
)
async def call_status(body: CallRequest, principal: Caller, request: Request) -> CallSummaryStatus:
    services = services_of(request)
    _require_enabled(services)
    _, poll_record = _state(request)
    if not poll_record.may_poll(principal.user_id, body.transcript_id):
        raise NotFoundError("no recent open or start of this call by this user")
    row = await services.summary_register.get(principal.tenant_id, body.transcript_id)
    status, can_summarise = workflow.wire_status(
        row,
        services.clock(),
        timedelta(minutes=_settings(services).claim_timeout_minutes),
    )
    return CallSummaryStatus(
        transcript_id=body.transcript_id,
        summary_status_code=status,
        can_summarise_ind=can_summarise,
    )


@router.post(
    "/api/v1/call-summary/calls/summarise",
    operation_id="callSummarySummarise",
    summary="Start summarising one call now",
    status_code=202,
    response_model=SummariseAccepted,
    responses={
        **_COMMON,
        **_NOT_FOUND,
        **_CRM,
        409: _problem("Already being summarised, already summarised, or no text any more."),
    },
)
async def summarise(body: CallRequest, principal: Caller, request: Request) -> SummariseAccepted:
    services = services_of(request)
    crm = _require_enabled(services)
    _require_branch(body)
    settings = _settings(services)
    require_remaining_lifetime(principal, services.settings.jwt, services.clock)
    context = _run_context(principal, body, request, services)
    await services.gateway.refuse_if_daily_limit_reached(DEFINITION.code, context)
    transcript = await _from_crm(
        crm.my_call_transcript(_crm_caller(request, body), str(body.transcript_id)),
        settings.max_range_days,
    )
    if transcript.transcript_status != "available" or transcript.body is None:
        raise SummaryNotStartableError("transcript not available; nothing claimed")
    timeout = timedelta(minutes=settings.claim_timeout_minutes)
    claimed = await workflow.claim(
        services.summary_register,
        workflow.Claimant(
            tenant_id=principal.tenant_id,
            company_code=body.company_code,
            branch_code=body.branch_code,
            caller_code="api",
            acting_user=principal.user_id,
            origin=context.origin,
        ),
        body.transcript_id,
        services.clock(),
        timeout,
    )
    if claimed is None:
        raise SummaryNotStartableError("claim lost: being summarised or already summarised")
    background, poll_record = _state(request)
    poll_record.allow(principal.user_id, body.transcript_id)
    agent_input = CallSummaryInput(
        transcript_text=transcript.body,
        language_code=transcript.language_code,
        call_date=date_part(transcript.call.called_on),
        company_name=settings.company_name,
        short_call_word_limit=settings.short_call_words,
    )
    background.start(
        _attempt(services, claimed, body.transcript_id, agent_input, context),
        name=f"call-summary-{claimed.attempt_count}",
    )
    return SummariseAccepted(
        transcript_id=body.transcript_id,
        summary_status_code="summarising",
        can_summarise_ind=False,
    )


async def _attempt(
    services: Services,
    claimed: ClaimResult,
    transcript_id: UUID,
    agent_input: CallSummaryInput,
    context: RunContext,
) -> None:
    await workflow.summarise_claimed(
        services.summary_register, claimed, transcript_id, agent_input, context, services.clock
    )


def _run_context(
    principal: Principal, body: RequestContext, request: Request, services: Services
) -> RunContext:
    return RunContext(
        tenant_id=principal.tenant_id,
        company_code=body.company_code,
        branch_code=body.branch_code,
        acting_user=principal.user_id,
        caller_code="api",
        correlation_id=request.state.correlation_id,
        origin=_origin(body),
        gateway=services.gateway,
    )
