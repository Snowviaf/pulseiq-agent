"""The sections and warnings of a call summary (contract 0.2.0, ``SummarySection`` and
``SummaryWarning``), and the plain words shown for each warning.

The section list is the first release. Titles are configuration (technical notes v0.4, section 10:
"the section titles, so wording changes need no release"); these are the defaults.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Final

SECTION_CODES: Final = (
    "customer_intent",
    "party",
    "travel_dates",
    "budget",
    "destinations",
    "must_haves",
    "nice_to_haves",
    "concerns",
    "open_questions",
    "urgency",
    "action_items",
)
"""In display order."""

DEFAULT_SECTION_TITLES: Final[Mapping[str, str]] = {
    "customer_intent": "What the client wants",
    "party": "Who is travelling",
    "travel_dates": "Travel dates",
    "budget": "Budget",
    "destinations": "Destinations",
    "must_haves": "Must-haves",
    "nice_to_haves": "Nice to have",
    "concerns": "Concerns",
    "open_questions": "Open questions",
    "urgency": "Urgency",
    "action_items": "Next steps",
}

OWNER_SECTION: Final = "action_items"
"""The only section whose items carry ``owner_code``."""
OWNER_CODES: Final = ("consultant", "client")

QUOTE_NOT_FOUND: Final = "quote_not_found"
UNCLEAR_AUDIO: Final = "unclear_audio"
AMBIGUOUS_VALUE: Final = "ambiguous_value"
SHORT_CALL: Final = "short_call"
LANGUAGE_NOT_ENGLISH: Final = "language_not_english"
NEEDS_CHECKING: Final = "needs_checking"
"""The general warning: the model doubted an item for a reason it named outside the list (X79)."""
DOUBT_CODES: Final = (UNCLEAR_AUDIO, AMBIGUOUS_VALUE)

SHORT_CALL_HEADLINE: Final = "Too short to summarise"


def warning_message(warning_code: str, section_title: str | None) -> str:
    """The plain words for a warning. Never any words from the call."""
    where = section_title or "This summary"
    if warning_code == QUOTE_NOT_FOUND:
        return (
            f"{where}: a point could not be tied to exact words in the call. "
            "Check it against the transcript."
        )
    if warning_code == UNCLEAR_AUDIO:
        return (
            f"{where}: some words were unclear in the recording. Check it against the transcript."
        )
    if warning_code == AMBIGUOUS_VALUE:
        return f"{where}: a number, date or name was ambiguous. Check it before relying on it."
    if warning_code == SHORT_CALL:
        return "The call was too short to summarise."
    if warning_code == NEEDS_CHECKING:
        return f"{where}: a point needs checking against the transcript."
    if warning_code == LANGUAGE_NOT_ENGLISH:
        return "The call was not in English, so this summary may be less reliable."
    return "Check this against the transcript."
