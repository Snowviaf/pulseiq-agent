"""Input, the model's reply, the stored summary and the output of the ``call_summary`` agent.

The stored summary (``StoredSummary``) is what ``summary_json`` holds. It keeps quote positions in
code points and no titles or warning wording: those are added when it is read
(:mod:`~pulseiq_agents.agents.call_summary.presentation`), so a title change needs no release and
a changed transcript can be re-checked. It also keeps the typed values for later agents (whether
the call is a holiday enquiry, party, travel dates, budget), which are not on the wire in S1
(technical notes v0.4, section 5).

Every model here holds client words: none of them shows its text in ``repr``.
"""

from __future__ import annotations

import re
from datetime import date
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

SCHEMA_VERSION = 1

# --- Input ---------------------------------------------------------------------------------------

_CALL_DATE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")


def strict_call_date(value: object) -> object:
    """For a ``call_date`` field read from JSON: ``YYYY-MM-DD`` exactly, or null. A date and time,
    a number or any other form is refused, not cut down (X85: never a guessed date)."""
    if value is None or isinstance(value, date):
        return value
    if isinstance(value, str) and _CALL_DATE.match(value):
        return value
    raise ValueError("call_date must be YYYY-MM-DD or null")


def date_part(as_recorded: str) -> date | None:
    """The date part of CRM's ``called_on`` (``yyyy-MM-ddTHH:mm:ss`` as recorded, no zone): the
    call's date where it was recorded. None when it is not of that form (never a made-up date)."""
    head = as_recorded[:10]
    if not _CALL_DATE.match(head):
        return None
    try:
        return date.fromisoformat(head)
    except ValueError:
        return None


class CallSummaryInput(BaseModel):
    """One transcript to summarise, as received (from CRM, or from the pipeline on stdin).

    ``call_date`` (X85) is used by the model only to tell past from future travel and to fill
    full dates in the typed values; None when not known, and then no date is worked out.
    ``company_name`` (X86) is ``CallSummary:CompanyName``: the spelling for headline and items.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    transcript_text: str
    language_code: str | None = None
    call_date: date | None = None
    company_name: str | None = None
    short_call_word_limit: int = Field(default=40, ge=0)

    def __repr__(self) -> str:
        return (
            f"CallSummaryInput(length={len(self.transcript_text)}, "
            f"language_code={self.language_code!r}, call_date={self.call_date})"
        )

    __str__ = __repr__


# --- The model's reply (prompts/v1/instructions.md describes it) --------------------------------


class ReplyItem(BaseModel):
    """One item as the model sent it. Only ``text`` must have the agreed shape; anything else
    that is wrong is read as absent (expert ruling X79)."""

    model_config = ConfigDict(extra="ignore")

    text: str = Field(min_length=1, max_length=1000, strict=True)
    quotes: Any = None
    owner_code: Any = None
    doubt_code: Any = None

    def quote_texts(self) -> list[str]:
        """The quotes that are text; anything else in the list is skipped."""
        quotes = self.quotes if isinstance(self.quotes, list) else []
        return [quote for quote in quotes if isinstance(quote, str)]


class ModelReply(BaseModel):
    """The JSON object the prompt asks for. Unusable only when it is not a JSON object, or has no
    headline or no sections list (X79); sections, items and typed values are read one by one, and
    one bad value drops only itself. The model's ``state_code`` is never used: a section is
    mentioned exactly when it has items."""

    model_config = ConfigDict(extra="ignore")

    headline: str = Field(min_length=1, strict=True)
    sections: list[Any]
    holiday_enquiry: Any = None
    party: Any = None
    travel_dates: Any = None
    budget: Any = None

    def __repr__(self) -> str:
        return f"ModelReply(sections={len(self.sections)})"

    __str__ = __repr__


# --- Typed values for later agents (kept in summary_json, not on the wire in S1) ---------------
# The model's own, not evidence-checked: an agent that uses them checks them against the items.


class Party(BaseModel):
    model_config = ConfigDict(extra="forbid")

    adults: int | None = Field(default=None, ge=0, le=99)
    children: int | None = Field(default=None, ge=0, le=99)
    child_ages: list[int] = Field(default_factory=list, max_length=20)


class TravelDates(BaseModel):
    model_config = ConfigDict(extra="forbid")

    from_date: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    to_date: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    flexibility: str | None = Field(default=None, max_length=200)


class Budget(BaseModel):
    model_config = ConfigDict(extra="forbid")

    amount: str | None = Field(default=None, pattern=r"^\d{1,12}(\.\d{1,2})?$")
    """A decimal string, never a float."""
    currency_code: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    firmness: Literal["firm", "indicative"] | None = None


class TypedValues(BaseModel):
    model_config = ConfigDict(extra="forbid")

    holiday_enquiry: bool | None = None
    """A genuine current holiday enquiry (True), a service call about an existing booking or not
    about a holiday (False), or not clear (None). Prompt v2 on (X86); None in v1 summaries."""
    party: Party | None = None
    travel_dates: TravelDates | None = None
    budget: Budget | None = None


# --- The stored summary (summary_json) -----------------------------------------------------------


class StoredEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    quote_text: str
    start: int = Field(ge=0)
    """Code points in the text the summary was made from."""
    end: int = Field(ge=1)
    start_utf16: int = Field(ge=0)
    """The same position in UTF-16 code units, as the wire gives it. Kept so a call whose text
    is withdrawn later (``body`` null) still has its offsets; when the text has changed, both
    are worked out again from the new text."""
    end_utf16: int = Field(ge=1)


class StoredItem(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    text: str
    low_confidence_ind: bool
    owner_code: str | None
    evidence: list[StoredEvidence]


class StoredSection(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    section_code: str
    state_code: Literal["mentioned", "not_mentioned"]
    items: list[StoredItem]


class StoredWarning(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    warning_code: str
    section_code: str | None


class StoredSummary(BaseModel):
    """``summary_json``. Never logged: it holds what the client said."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: int = SCHEMA_VERSION
    headline: str = Field(max_length=200)
    sections: list[StoredSection]
    warnings: list[StoredWarning]
    values: TypedValues = Field(default_factory=TypedValues)

    def __repr__(self) -> str:
        return f"StoredSummary(sections={len(self.sections)}, warnings={len(self.warnings)})"

    __str__ = __repr__


# --- Output --------------------------------------------------------------------------------------


class RunInfo(BaseModel):
    """How the summary was made, when a model was called."""

    model_config = ConfigDict(frozen=True)

    run_id: UUID
    model_name: str
    prompt_version: str
    ai_agent_version: str


class CallSummaryOutput(BaseModel):
    """A summary ready to store. ``run`` is None when no model was called (a short call)."""

    model_config = ConfigDict(frozen=True)

    summary: StoredSummary
    run: RunInfo | None
    content_hash: str
    word_count: int
    ai_agent_version: str

    def __repr__(self) -> str:
        return f"CallSummaryOutput(word_count={self.word_count}, run={self.run!r})"

    __str__ = __repr__
