"""Claim, summarise and finish one transcript: the steps both callers share.

Used by ``callSummarySummarise`` (caller ``api``, in the background after the 202) and by
``pulseiq-agents run call-summary`` (caller ``job``). Neither retries inside the service: one
call here is one attempt (X64).

* :func:`claim` claims the transcript (``pulseiq_agents_summary``, technical notes v0.4, section 4).
* :func:`summarise_claimed` runs the agent and writes ``ready`` or ``failed`` at the claim's
  ``lock_ver``. A run whose claim was taken over meanwhile writes nothing (X71).
* If the work is cancelled (the service stopping) nothing is written: the row stays
  ``summarising`` and the claim times out, so the call becomes startable again.
* :func:`wire_status` is the one rule for ``summary_status_code`` and ``can_summarise_ind``.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal
from uuid import UUID

from pulseiq_agents.agents.call_summary.agent import DEFINITION, run, stored_json
from pulseiq_agents.agents.call_summary.models import CallSummaryInput
from pulseiq_agents.platform.db.interface import (
    ClaimResult,
    SummaryClaim,
    SummaryOutcome,
    SummaryRecord,
    SummaryState,
)
from pulseiq_agents.platform.db.register import SummaryRegister
from pulseiq_agents.platform.errors import ModelCallError
from pulseiq_agents.platform.ids import new_id
from pulseiq_agents.platform.logs import error_fields
from pulseiq_agents.platform.run_context import RunContext

WireStatus = Literal["pending", "summarising", "ready", "failed"]
WIRE_STATUSES: tuple[WireStatus, ...] = ("ready", "summarising", "pending", "failed")
"""The four values, in the order the contract's example lists the counts."""

Clock = Callable[[], datetime]

_log = logging.getLogger(__name__)

# failure_class_code -> failure_message_code, and the plain words for each message code.
_MESSAGE_FOR_CLASS = {
    "llm_provider": "model_unavailable",
    "credential": "model_key_rejected",
    "limit": "daily_limit_reached",
    "logic": "reply_unusable",
}
FAILURE_MESSAGES = {
    "model_unavailable": (
        "The AI model could not be reached or did not answer in time. Trying again may help."
    ),
    "model_key_rejected": (
        "The AI service refused this installation's key. Trying again will not help until an "
        "administrator fixes it."
    ),
    "daily_limit_reached": "The daily AI limit was reached. Try again tomorrow.",
    "reply_unusable": "The AI model's answer could not be used. Trying again may help.",
    "unexpected_error": "Something went wrong while summarising. Trying again may help.",
}
RETRYABLE_CLASSES = frozenset({"llm_provider"})
"""Failures the pipeline may try again below its attempt limit (X64)."""


def wire_status(
    row: SummaryRecord | SummaryState | None, now: datetime, claim_timeout: timedelta
) -> tuple[WireStatus, bool]:
    """``summary_status_code`` and ``can_summarise_ind`` (technical notes v0.4, section 4)."""
    if row is None:
        return "pending", True
    if row.status_code == "summarising":
        return "summarising", row.claimed_on < now - claim_timeout
    if row.status_code == "ready":
        return "ready", False
    return "failed", True


def failure_message(failure_message_code: str | None) -> str:
    return FAILURE_MESSAGES.get(failure_message_code or "", FAILURE_MESSAGES["unexpected_error"])


@dataclass(frozen=True)
class Claimant:
    """Who claims: tenant context, caller, acting user and origin (``updated_at``)."""

    tenant_id: str
    company_code: str
    branch_code: str
    caller_code: Literal["api", "job"]
    acting_user: str
    origin: str


async def claim(
    register: SummaryRegister,
    claimant: Claimant,
    transcript_id: UUID,
    now: datetime,
    claim_timeout: timedelta,
) -> ClaimResult | None:
    """Claim the transcript, or None when it is being summarised or already has a summary."""
    return await register.claim(
        SummaryClaim(
            id=new_id(),
            tenant_id=claimant.tenant_id,
            company_code=claimant.company_code,
            branch_code=claimant.branch_code,
            transcript_id=transcript_id,
            caller_code=claimant.caller_code,
            claimed_on=now,
            stale_before=now - claim_timeout,
            acting_user=claimant.acting_user,
            updated_at=claimant.origin,
        )
    )


@dataclass(frozen=True)
class AttemptResult:
    """How one attempt ended. ``written`` is False when a newer claim had taken over."""

    status_code: Literal["ready", "failed"]
    failure_class_code: str | None
    written: bool


async def summarise_claimed(
    register: SummaryRegister,
    claimed: ClaimResult,
    transcript_id: UUID,
    agent_input: CallSummaryInput,
    context: RunContext,
    clock: Clock,
) -> AttemptResult:
    """Run the agent for a claimed transcript and write the outcome. A cancellation is not
    caught: nothing is written and the claim is left to time out."""
    try:
        output = await run(agent_input, context)
    except ModelCallError as error:
        failure_class: str = error.failure_class
        message_code = _MESSAGE_FOR_CLASS.get(failure_class, "unexpected_error")
        _log.warning(
            "Call summary failed",
            extra={"failure_class_code": failure_class, "problem_type": error.type_uri},
        )
        outcome = _failed(failure_class, message_code, context, clock)
    except Exception as error:  # noqa: BLE001 - recorded as failed; logged by type and place
        _log.error("Call summary failed unexpectedly", extra=error_fields(error))
        outcome = _failed("logic", "unexpected_error", context, clock)
    else:
        now = clock()
        outcome = SummaryOutcome(
            status_code="ready",
            summary_json=stored_json(output.summary),
            headline=output.summary.headline,
            warning_count=len(output.summary.warnings),
            content_hash=output.content_hash,
            ai_agent_version=output.ai_agent_version,
            prompt_version=None if output.run is None else output.run.prompt_version,
            model_name=None if output.run is None else output.run.model_name,
            summarised_on=now,
            run_id=None if output.run is None else output.run.run_id,
            acting_user=context.acting_user,
            updated_on=now,
            updated_at=context.origin,
        )
    written = await register.finish(context.tenant_id, transcript_id, claimed.lock_ver, outcome)
    if not written:
        _log.warning(
            "Call summary result dropped: its claim was taken over meanwhile",
            extra={"attempt_count": claimed.attempt_count},
        )
    else:
        _log.info(
            "Call summary attempt finished",
            extra={
                "summary_status_code": outcome.status_code,
                "attempt_count": claimed.attempt_count,
                "ai_agent_code": DEFINITION.code,
            },
        )
    return AttemptResult(outcome.status_code, outcome.failure_class_code, written)


def _failed(
    failure_class: str, message_code: str, context: RunContext, clock: Clock
) -> SummaryOutcome:
    return SummaryOutcome(
        status_code="failed",
        failure_class_code=failure_class,
        failure_message_code=message_code,
        acting_user=context.acting_user,
        updated_on=clock(),
        updated_at=context.origin,
    )
