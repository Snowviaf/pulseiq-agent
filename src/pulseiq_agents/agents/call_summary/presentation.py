"""A stored summary as the wire's ``CallSummary`` parts: titles, warning words, UTF-16 offsets.

When it is read (technical notes v0.4, section 5, "If the text changes"):

* the text CRM returns has the stored ``content_hash``: the stored positions are used;
* it has changed: every quote is located again in the new text; a quote no longer found is
  dropped, and an item left with none is marked ``low_confidence_ind`` with a ``quote_not_found``
  warning for its section;
* there is no text (``not_available``): the stored quotes and offsets are returned; the UI shows
  the quote on its own.

Section titles come from configuration (a mapping passed in), falling back to the defaults.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from pulseiq_agents.agents.call_summary import sections as s
from pulseiq_agents.agents.call_summary.agent import evidence_at
from pulseiq_agents.agents.call_summary.evidence import locate
from pulseiq_agents.agents.call_summary.models import (
    StoredItem,
    StoredSummary,
    StoredWarning,
)
from pulseiq_agents.agents.call_summary.text import content_hash


def load(summary_json: str) -> StoredSummary:
    """``summary_json`` as written by the agent."""
    return StoredSummary.model_validate_json(summary_json)


def relocated(summary: StoredSummary, body: str | None, stored_hash: str | None) -> StoredSummary:
    """The summary with its quotes located again if ``body`` is not the text it was made from."""
    if body is None or stored_hash == content_hash(body):
        return summary
    sections = []
    added: list[StoredWarning] = []
    for section in summary.sections:
        items = []
        lost = False
        for item in section.items:
            evidence = []
            for entry in item.evidence:
                span = locate(entry.quote_text, body)
                if span is not None:
                    evidence.append(evidence_at(body, span))
            if item.evidence and not evidence:
                lost = True
            items.append(
                StoredItem(
                    text=item.text,
                    low_confidence_ind=item.low_confidence_ind or not evidence,
                    owner_code=item.owner_code,
                    evidence=evidence,
                )
            )
        sections.append(section.model_copy(update={"items": items}))
        already = any(
            w.warning_code == s.QUOTE_NOT_FOUND and w.section_code == section.section_code
            for w in summary.warnings
        )
        if lost and not already:
            added.append(
                StoredWarning(warning_code=s.QUOTE_NOT_FOUND, section_code=section.section_code)
            )
    return summary.model_copy(
        update={"sections": sections, "warnings": [*summary.warnings, *added]}
    )


def wire_parts(summary: StoredSummary, titles: Mapping[str, str]) -> dict[str, Any]:
    """``headline``, ``sections`` and ``warnings`` of the wire's ``CallSummary``."""

    def title(code: str | None) -> str | None:
        if code is None:
            return None
        return titles.get(code) or s.DEFAULT_SECTION_TITLES.get(code) or code

    return {
        "headline": summary.headline,
        "sections": [
            {
                "section_code": section.section_code,
                "section_title": title(section.section_code),
                "state_code": section.state_code,
                "items": [
                    {
                        "text": item.text,
                        "low_confidence_ind": item.low_confidence_ind,
                        "owner_code": item.owner_code,
                        "evidence": [
                            {
                                "quote_text": e.quote_text,
                                "start_offset": e.start_utf16,
                                "end_offset": e.end_utf16,
                            }
                            for e in item.evidence
                        ],
                    }
                    for item in section.items
                ],
            }
            for section in summary.sections
        ],
        "warnings": [
            {
                "warning_code": w.warning_code,
                "section_code": w.section_code,
                "message": s.warning_message(w.warning_code, title(w.section_code)),
            }
            for w in summary.warnings
        ],
    }
