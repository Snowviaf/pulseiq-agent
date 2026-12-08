"""The ``call_summary`` agent (PulseIQ Agent 1): a summary of one call, every fact tied to words
that were said (technical notes v0.4, section 5).

1. Count the words (:func:`~pulseiq_agents.agents.call_summary.text.count_words`, both paths, X70).
   Under the limit: no model call, a "too short" summary (expert default X7).
2. Otherwise one model call through the gateway, prompt v2 (X84 to X86), the transcript fenced
   as data, with the call date and the company name before it. Prompt v1 stays in the package.
3. Parse the reply as JSON of the shape the prompt gives. Not usable: ``ModelReplyUnusableError``
   (failure class ``logic``). The gateway has already written a ``succeeded`` run row: the call
   was made and billed (X65).
4. The evidence check in code: each quote is found in the transcript or dropped
   (:mod:`~pulseiq_agents.agents.call_summary.evidence`). An item left with no quote is marked
   ``low_confidence_ind`` and its section gets a ``quote_not_found`` warning.
5. Sections in the release's order; a section with no items is ``not_mentioned`` whatever the
   model said; unknown sections are dropped. A language other than English adds a warning.
6. Typed values (``holiday_enquiry``, party, travel dates, budget) are kept only when each has
   the agreed shape; they stay in ``summary_json`` and are not on the wire.

Two callers use it unchanged: ``callSummarySummarise`` (caller ``api``) and
``pulseiq-agents run call-summary`` (caller ``job``).
"""

from __future__ import annotations

import json
import logging
import re
from datetime import date

from pydantic import ValidationError

from pulseiq_agents.agents.base import AgentDefinition
from pulseiq_agents.agents.call_summary import sections as s
from pulseiq_agents.agents.call_summary.evidence import Span, locate, to_utf16
from pulseiq_agents.agents.call_summary.models import (
    Budget,
    CallSummaryInput,
    CallSummaryOutput,
    ModelReply,
    Party,
    ReplyItem,
    RunInfo,
    StoredEvidence,
    StoredItem,
    StoredSection,
    StoredSummary,
    StoredWarning,
    TravelDates,
    TypedValues,
)
from pulseiq_agents.agents.call_summary.text import content_hash, count_words
from pulseiq_agents.platform.errors import ModelReplyUnusableError
from pulseiq_agents.platform.run_context import ModelCall, RunContext

DEFINITION = AgentDefinition(
    code="call_summary",
    version="1.1.0",
    prompt_version="v2",
    package="pulseiq_agents.agents.call_summary",
)

MAX_OUTPUT_TOKENS = 16_000
"""A long call's summary is about 9,000 characters of JSON (Stage 0, 11.1), with room for the
model's thinking."""
MAX_QUOTES_PER_ITEM = 3
HEADLINE_LENGTH = 200
FENCE = "<<<TRANSCRIPT>>>"
"""Marks the start and end of the transcript in the prompt. Removed from the text if it occurs."""
NOT_GIVEN = "not given"
"""What the prompt says for a call date or company name that is not known."""

_log = logging.getLogger(__name__)
_JSON_BLOCK = re.compile(r"^```(?:json)?\s*(.*?)\s*```$", re.DOTALL)


async def run(agent_input: CallSummaryInput, context: RunContext) -> CallSummaryOutput:
    """Summarise one transcript. See the module docstring."""
    text = agent_input.transcript_text
    words = count_words(text)
    if words < agent_input.short_call_word_limit:
        return CallSummaryOutput(
            summary=short_call_summary(agent_input.language_code),
            run=None,
            content_hash=content_hash(text),
            word_count=words,
            ai_agent_version=DEFINITION.version,
        )
    result = await context.gateway.call(
        ModelCall(
            ai_agent_code=DEFINITION.code,
            ai_agent_version=DEFINITION.version,
            prompt_version=DEFINITION.prompt_version,
            instructions=DEFINITION.prompt("instructions.md"),
            user_prompt=user_prompt(text, agent_input.call_date, agent_input.company_name),
            max_output_tokens=MAX_OUTPUT_TOKENS,
            effort="medium",
        ),
        context,
    )
    reply = parse_reply(result.text)
    summary = assemble(reply, text, agent_input.language_code)
    return CallSummaryOutput(
        summary=summary,
        run=RunInfo(
            run_id=result.run_id,
            model_name=result.model_name,
            prompt_version=DEFINITION.prompt_version,
            ai_agent_version=DEFINITION.version,
        ),
        content_hash=content_hash(text),
        word_count=words,
        ai_agent_version=DEFINITION.version,
    )


_WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
"""English names, not the machine's locale's."""
_PLACEHOLDER = re.compile(r"\{(call_date|company_name|transcript)\}")


def user_prompt(
    transcript_text: str, call_date: date | None = None, company_name: str | None = None
) -> str:
    """The user prompt: the call date (with its weekday, which the model need not work out),
    the company name, and the transcript between the fences, as data.
    One pass over the template: nothing put in is itself searched for placeholders."""
    values = {
        "call_date": (
            NOT_GIVEN
            if call_date is None
            else f"{call_date.isoformat()} ({_WEEKDAYS[call_date.weekday()]})"
        ),
        "company_name": (company_name or NOT_GIVEN).replace(FENCE, " "),
        "transcript": transcript_text.replace(FENCE, " "),
    }
    return _PLACEHOLDER.sub(lambda match: values[match.group(1)], DEFINITION.prompt("user.md"))


def short_call_summary(language_code: str | None) -> StoredSummary:
    """Every section ``not_mentioned``, the fixed headline and a ``short_call`` warning."""
    warnings = [StoredWarning(warning_code=s.SHORT_CALL, section_code=None)]
    warnings += _language_warning(language_code)
    return StoredSummary(
        headline=s.SHORT_CALL_HEADLINE,
        sections=[
            StoredSection(section_code=code, state_code="not_mentioned", items=[])
            for code in s.SECTION_CODES
        ],
        warnings=warnings,
    )


def parse_reply(reply_text: str) -> ModelReply:
    """The reply as :class:`ModelReply`, or ``ModelReplyUnusableError``. A ```json fence around
    the object is tolerated. Nothing of the reply is logged: only what was wrong, by kind."""
    candidate = reply_text.strip()
    fenced = _JSON_BLOCK.match(candidate)
    if fenced:
        candidate = fenced.group(1)
    try:
        return ModelReply.model_validate_json(candidate)
    except ValidationError as error:
        kinds = sorted({problem["type"] for problem in error.errors()})
        _log.warning(
            "Call summary reply not usable", extra={"problem_kinds": ",".join(kinds)[:200]}
        )
        raise ModelReplyUnusableError("call summary reply is not the agreed JSON") from None


def assemble(reply: ModelReply, text: str, language_code: str | None) -> StoredSummary:
    """The stored summary from the reply: sections in order, the evidence check, warnings."""
    by_code: dict[str, list[ReplyItem]] = {}
    dropped_sections = dropped_items = 0
    for section in reply.sections:
        code = section.get("section_code") if isinstance(section, dict) else None
        if code not in s.SECTION_CODES or code in by_code:
            dropped_sections += 1
            continue
        raw_items = section.get("items")
        by_code[code] = []
        for raw in raw_items if isinstance(raw_items, list) else []:
            try:
                by_code[code].append(ReplyItem.model_validate(raw))
            except ValidationError:
                dropped_items += 1
    if dropped_sections or dropped_items:
        _log.info(
            "Call summary reply had parts dropped",
            extra={"dropped_sections": dropped_sections, "dropped_items": dropped_items},
        )

    stored: list[StoredSection] = []
    warnings: list[StoredWarning] = []
    quotes_kept = quotes_dropped = 0
    for code in s.SECTION_CODES:
        items: list[StoredItem] = []
        section_warnings: list[str] = []
        for item in by_code.get(code, []):
            evidence: list[StoredEvidence] = []
            for quote in item.quote_texts()[:MAX_QUOTES_PER_ITEM]:
                span = locate(quote, text)
                if span is None:
                    quotes_dropped += 1
                    continue
                quotes_kept += 1
                evidence.append(evidence_at(text, span))
            doubt = item.doubt_code
            low_confidence = not evidence or doubt is not None
            if not evidence:
                section_warnings.append(s.QUOTE_NOT_FOUND)
            if doubt is not None:
                section_warnings.append(doubt if doubt in s.DOUBT_CODES else s.NEEDS_CHECKING)
            owner = item.owner_code if code == s.OWNER_SECTION else None
            items.append(
                StoredItem(
                    text=item.text,
                    low_confidence_ind=low_confidence,
                    owner_code=owner if owner in s.OWNER_CODES else None,
                    evidence=evidence,
                )
            )
        stored.append(
            StoredSection(
                section_code=code,
                state_code="mentioned" if items else "not_mentioned",
                items=items,
            )
        )
        warnings += [
            StoredWarning(warning_code=w, section_code=code)
            for w in dict.fromkeys(section_warnings)
        ]
    warnings += _language_warning(language_code)
    _log.info(
        "Call summary assembled",
        extra={"quotes_kept": quotes_kept, "quotes_dropped": quotes_dropped},
    )
    return StoredSummary(
        headline=_headline(reply.headline),
        sections=stored,
        warnings=warnings,
        values=_typed_values(reply),
    )


def evidence_at(text: str, span: Span) -> StoredEvidence:
    """The evidence entry for a found quote: the ORIGINAL text at the span, both position kinds."""
    return StoredEvidence(
        quote_text=text[span.start : span.end],
        start=span.start,
        end=span.end,
        start_utf16=to_utf16(text, span.start),
        end_utf16=to_utf16(text, span.end),
    )


def _headline(headline: str) -> str:
    one_line = " ".join(headline.split())
    if len(one_line) <= HEADLINE_LENGTH:
        return one_line
    return one_line[: HEADLINE_LENGTH - 1].rstrip() + "…"


def _language_warning(language_code: str | None) -> list[StoredWarning]:
    """``language_not_english`` when the primary subtag is not ``en``; none when unknown."""
    if language_code is None or not language_code.strip():
        return []
    primary = language_code.strip().replace("_", "-").split("-")[0].lower()
    if primary == "en":
        return []
    return [StoredWarning(warning_code=s.LANGUAGE_NOT_ENGLISH, section_code=None)]


def _typed_values(reply: ModelReply) -> TypedValues:
    """Each typed value kept only if it has the agreed shape; a bad one is dropped, not fatal."""
    values: dict[str, object] = {}
    if isinstance(reply.holiday_enquiry, bool):
        values["holiday_enquiry"] = reply.holiday_enquiry
    elif reply.holiday_enquiry is not None:
        _log.info("Call summary typed value dropped", extra={"typed_value": "holiday_enquiry"})
    for name, model in (("party", Party), ("travel_dates", TravelDates), ("budget", Budget)):
        raw = getattr(reply, name)
        if raw is None:
            continue
        try:
            values[name] = model.model_validate(raw)
        except ValidationError:
            _log.info("Call summary typed value dropped", extra={"typed_value": name})
    return TypedValues.model_validate(values)


def stored_json(summary: StoredSummary) -> str:
    """``summary_json`` as written: compact JSON, non-ASCII kept as is."""
    return json.dumps(summary.model_dump(mode="json"), ensure_ascii=False, separators=(",", ":"))
