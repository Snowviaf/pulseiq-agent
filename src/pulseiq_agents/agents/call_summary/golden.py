"""The golden set: reference summaries of real calls, and how a run of the agent is scored against
them (technical notes v0.4, section 9; ruling X72, the form still to be agreed by the AI team).

One JSON file per call, in a folder on STUK named by ``CallSummary:GoldenSetFolder``::

    {
      "transcript_id": "<uuid>",
      "text": "<the transcript, as stored>",
      "language_code": "en",
      "call_date": "2026-11-20",
      "reference": {
        "sections": {"customer_intent": "mentioned", "budget": "not_mentioned"}
      }
    }

``call_date`` (``YYYY-MM-DD``, as the pipeline gives it, X85) may be null or absent; with it the
run sees each call as the live paths do. ``reference.sections`` gives, per section code, whether
the call covered it. A section the file leaves out is not scored for that call. Further keys in
``reference`` (the reference wording, for the AI team's own reading) are allowed and ignored here.

Per section the score is:

* **agreement**: of the calls whose reference gives the section, the share where the agent said
  the same (``mentioned`` or ``not_mentioned``);
* **verified quotes**: of the items the agent wrote in that section, the share with at least one
  quote found in the transcript.

The report holds these numbers and counts only: no words from any call.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from pulseiq_agents.agents.call_summary.models import StoredSummary, strict_call_date
from pulseiq_agents.agents.call_summary.sections import SECTION_CODES


class GoldenReference(BaseModel):
    model_config = ConfigDict(extra="allow", frozen=True)

    sections: dict[str, Literal["mentioned", "not_mentioned"]]


class GoldenCall(BaseModel):
    """One file of the golden set."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    transcript_id: UUID
    text: str = Field(min_length=1)
    language_code: str | None = None
    call_date: date | None = None
    reference: GoldenReference

    _call_date_form = field_validator("call_date", mode="before")(strict_call_date)

    def __repr__(self) -> str:
        return f"GoldenCall(transcript_id={self.transcript_id})"

    __str__ = __repr__


@dataclass
class SectionScore:
    calls_scored: int = 0
    calls_agreeing: int = 0
    items: int = 0
    items_with_verified_quote: int = 0

    def agreement(self) -> float | None:
        return None if not self.calls_scored else self.calls_agreeing / self.calls_scored

    def verified_quote_share(self) -> float | None:
        return None if not self.items else self.items_with_verified_quote / self.items


@dataclass
class GoldenReport:
    files: int = 0
    unreadable_files: int = 0
    summarised: int = 0
    failed: list[str] = field(default_factory=list)
    """Transcript ids (not words) of calls the agent could not summarise, with the class."""
    sections: dict[str, SectionScore] = field(
        default_factory=lambda: {code: SectionScore() for code in SECTION_CODES}
    )

    def add(self, call: GoldenCall, summary: StoredSummary) -> None:
        self.summarised += 1
        said = {section.section_code: section for section in summary.sections}
        for code, score in self.sections.items():
            section = said.get(code)
            if section is not None:
                score.items += len(section.items)
                score.items_with_verified_quote += sum(1 for item in section.items if item.evidence)
            expected = call.reference.sections.get(code)
            if expected is not None:
                score.calls_scored += 1
                state = section.state_code if section is not None else "not_mentioned"
                score.calls_agreeing += int(state == expected)

    def as_dict(self) -> dict[str, object]:
        """Numbers only."""
        return {
            "files": self.files,
            "unreadable_files": self.unreadable_files,
            "summarised": self.summarised,
            "failed": self.failed,
            "sections": {
                code: {
                    "calls_scored": s.calls_scored,
                    "agreement": _rounded(s.agreement()),
                    "items": s.items,
                    "verified_quote_share": _rounded(s.verified_quote_share()),
                }
                for code, s in self.sections.items()
            },
        }


def _rounded(value: float | None) -> float | None:
    return None if value is None else round(value, 3)
