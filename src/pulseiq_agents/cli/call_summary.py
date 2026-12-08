"""``pulseiq-agents run call-summary``: the pipeline's caller of the call summary (technical notes
v0.4, section 7; card task 7).

The AI team's pipeline (step 3) runs it for a transcript it has just stored, with no signed-in
user: caller ``job``, user ``AICALLPIPE``, tenant context from ``ServiceIdentity``. It calls no
NovaDhruv API: the pipeline hands in the text.

Input, on standard input only (never the command line, which shows in the process list, and never
a file left on disk), one JSON object, UTF-8::

    {"transcript_id": "<uuid>", "text": "<the transcript>", "language_code": "en",
     "call_date": "2026-12-08"}

``language_code`` and ``call_date`` may be null or absent. ``call_date`` is the call's date as
recorded, ``YYYY-MM-DD`` exactly (X85); it is never made up when absent. Output, on standard
output, one line of JSON with no client words: ``outcome``, ``transcript_id``,
``attempt_count``, ``failure_class_code``, ``correlation_id``. The exit code is what the
pipeline acts on:

====  ===================  ========================================================================
0     done                 the summary is ready (a short call included)
3     skipped              summaries are off, or the call is being summarised or already has one
4     failed, retryable    the model could not be reached; attempts below CallSummary:JobAttempts
5     failed for good      any other failure, or the attempt limit is reached
6     daily limit reached  nothing was claimed (or the limit was reached mid-run); try tomorrow
7     bad input            standard input is not the agreed JSON; nothing was claimed
2     cannot start         configuration, secrets or the database (as every command)
====  ===================  ========================================================================

There is no retry inside the service (X64): the pipeline decides when to run it again.
"""

from __future__ import annotations

import json
import logging
import sys
from datetime import date, timedelta
from typing import BinaryIO, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from pulseiq_agents.agents.call_summary import DEFINITION, CallSummaryInput, workflow
from pulseiq_agents.agents.call_summary.models import strict_call_date
from pulseiq_agents.platform.config import SERVICE_NAME
from pulseiq_agents.platform.errors import DailyLimitReachedError
from pulseiq_agents.platform.ids import new_correlation_id
from pulseiq_agents.platform.logs import CORRELATION_ID
from pulseiq_agents.platform.run_context import JOB_USER_CODE, RunContext
from pulseiq_agents.platform.services import Services

EXIT_DONE = 0
EXIT_SKIPPED = 3
EXIT_FAILED_RETRYABLE = 4
EXIT_FAILED_FOR_GOOD = 5
EXIT_DAILY_LIMIT = 6
EXIT_BAD_INPUT = 7

MAX_INPUT_BYTES = 4 * 1024 * 1024
"""A 15-minute call is about 15 KB of text; anything near this limit is not a transcript."""

Outcome = Literal[
    "done", "skipped", "failed_retryable", "failed_for_good", "daily_limit_reached", "bad_input"
]
_EXIT: dict[Outcome, int] = {
    "done": EXIT_DONE,
    "skipped": EXIT_SKIPPED,
    "failed_retryable": EXIT_FAILED_RETRYABLE,
    "failed_for_good": EXIT_FAILED_FOR_GOOD,
    "daily_limit_reached": EXIT_DAILY_LIMIT,
    "bad_input": EXIT_BAD_INPUT,
}

_log = logging.getLogger(__name__)


class PipelineInput(BaseModel):
    """What the pipeline sends on standard input."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    transcript_id: UUID
    text: str = Field(min_length=1)
    language_code: str | None = Field(default=None, max_length=35)
    call_date: date | None = None

    _call_date_form = field_validator("call_date", mode="before")(strict_call_date)

    def __repr__(self) -> str:
        return f"PipelineInput(transcript_id={self.transcript_id}, length={len(self.text)})"

    __str__ = __repr__


def read_input(stream: BinaryIO) -> PipelineInput | None:
    """The input, or None (logged by kind only: the input is never echoed)."""
    raw = stream.read(MAX_INPUT_BYTES + 1)
    if len(raw) > MAX_INPUT_BYTES:
        _log.warning("Call summary input refused", extra={"reason": "too_large"})
        return None
    try:
        return PipelineInput.model_validate_json(raw.removeprefix(b"\xef\xbb\xbf"))
    except ValidationError as error:
        fields = sorted({".".join(str(p) for p in problem["loc"]) for problem in error.errors()})
        _log.warning(
            "Call summary input refused",
            extra={"reason": "not_the_agreed_json", "invalid_fields": ",".join(fields)[:200]},
        )
        return None


async def run_call_summary(services: Services, stream: BinaryIO) -> int:
    """Read the input, claim, summarise, write; print the outcome; return the exit code."""
    correlation_id = new_correlation_id()
    CORRELATION_ID.set(correlation_id)
    attempt: int | None = None
    failure_class: str | None = None
    transcript_id: UUID | None = None

    def finish(outcome: Outcome) -> int:
        print(
            json.dumps(
                {
                    "outcome": outcome,
                    "transcript_id": None if transcript_id is None else str(transcript_id),
                    "attempt_count": attempt,
                    "failure_class_code": failure_class,
                    "correlation_id": correlation_id,
                }
            )
        )
        sys.stdout.flush()
        _log.info(
            "Call summary command finished",
            extra={"outcome": outcome, "attempt_count": attempt},
        )
        return _EXIT[outcome]

    pipeline_input = read_input(stream)
    if pipeline_input is None:
        return finish("bad_input")
    transcript_id = pipeline_input.transcript_id
    settings = services.settings.call_summary
    if not settings.summaries_enabled:
        return finish("skipped")  # X66
    identity = services.settings.service_identity
    context = RunContext(
        tenant_id=identity.tenant_id,
        company_code=identity.company_code,
        branch_code=identity.branch_code,
        acting_user=JOB_USER_CODE,
        caller_code="job",
        correlation_id=correlation_id,
        origin=SERVICE_NAME,
        gateway=services.gateway,
    )
    try:
        await services.gateway.refuse_if_daily_limit_reached(DEFINITION.code, context)
    except DailyLimitReachedError:
        return finish("daily_limit_reached")
    claimed = await workflow.claim(
        services.summary_register,
        workflow.Claimant(
            tenant_id=identity.tenant_id,
            company_code=identity.company_code,
            branch_code=identity.branch_code,
            caller_code="job",
            acting_user=JOB_USER_CODE,
            origin=SERVICE_NAME,
        ),
        transcript_id,
        services.clock(),
        timedelta(minutes=settings.claim_timeout_minutes),
    )
    if claimed is None:
        return finish("skipped")
    attempt = claimed.attempt_count
    result = await workflow.summarise_claimed(
        services.summary_register,
        claimed,
        transcript_id,
        CallSummaryInput(
            transcript_text=pipeline_input.text,
            language_code=pipeline_input.language_code,
            call_date=pipeline_input.call_date,
            company_name=settings.company_name,
            short_call_word_limit=settings.short_call_words,
        ),
        context,
        services.clock,
    )
    failure_class = result.failure_class_code
    if not result.written:
        return finish("skipped")  # a newer claim took over while this one ran
    if result.status_code == "ready":
        return finish("done")
    if failure_class == "limit":
        return finish("daily_limit_reached")
    retryable = failure_class in workflow.RETRYABLE_CLASSES and attempt < settings.job_attempts
    return finish("failed_retryable" if retryable else "failed_for_good")
