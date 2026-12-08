"""Input, the model's reply, the stored summary and the output of the ``call_summary`` agent.

The stored summary (``StoredSummary``) is what ``summary_json`` holds. It keeps quote positions in
code points and no titles or warning wording: those are added when it is read
(:mod:`~pulseiq_agents.agents.call_summary.presentation`), so a title change needs no release and
a changed transcript can be re-checked. It also keeps the typed values for later agents (party,
travel dates, budget), which are not on the wire in S1 (technical notes v0.4, section 5).

Every model here holds client words: none of them shows its text in ``repr``.
"""

from __future__ import annotations

from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

SCHEMA_VERSION = 1

# --- Input ---------------------------------------------------------------------------------------


class CallSummaryInput(BaseModel):
    """One transcript to summarise, as received (from CRM, or from the pipeline on stdin)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    transcript_text: str
    language_code: str | None = None
    short_call_word_limit: int = Field(default=40, ge=0)

    def __repr__(self) -> str:
        return (
            f"CallSummaryInput(length={len(self.transcript_text)}, "
            f"language_code={self.language_code!r})"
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
    party: Any = None
    travel_dates: Any = None
    budget: Any = None

    def __repr__(self) -> str:
        return f"ModelReply(sections={len(self.sections)})"

    __str__ = __repr__


# --- Typed values for later agents (kept in summary_json, not on the wire in S1) ---------------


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
