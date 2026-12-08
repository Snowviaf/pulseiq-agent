"""What the two Nova.CRM.Api reads answer, and how they fail (Call Type Register contract 0.6.1).

The reads are ``callTypeRegisterMyCalls`` (``POST /api/v1/calltyperegister/my-calls``) and
``callTypeRegisterMyCallTranscript`` (``POST /api/v1/calltyperegister/my-calls/transcript``),
in ``expert/calltyperegister/api/openapi-Nova.CRM.Api.calltyperegister.yaml`` lines 949 to 1169,
schemas ``MyCallEntry``, ``MyCallsResult`` and ``MyCallTranscriptResult`` (lines 2078 to 2182).

Both are called with the signed-in consultant's own token and the browser's seven RequestContext
fields, unchanged (call-summary technical notes v0.4, section 2). Nothing here is stored: the call
facts and names are read each time (D139). The transcript text is never logged.

The exceptions say what CRM did, not what the caller is told: the API maps them to its own
answers in one place (expert ruling X67).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Literal, Protocol

TranscriptStatus = Literal["available", "not_available"]


@dataclass(frozen=True)
class CrmCaller:
    """Who the read is for: the bearer token as received, and the seven RequestContext fields."""

    token: str
    tenant_id: str
    company_code: str
    branch_code: str
    user_id: str
    browser_locale: str
    browser_timezone: str
    ip_address: str | None
    correlation_id: str

    def __repr__(self) -> str:  # the token never reaches a log line or a traceback's locals
        return f"CrmCaller(user_id={self.user_id!r}, correlation_id={self.correlation_id!r})"

    def context(self) -> dict[str, str | None]:
        """The seven RequestContext fields, as sent in the body."""
        return {
            "tenant_id": self.tenant_id,
            "company_code": self.company_code,
            "branch_code": self.branch_code,
            "user_id": self.user_id,
            "browser_locale": self.browser_locale,
            "browser_timezone": self.browser_timezone,
            "ip_address": self.ip_address,
        }


@dataclass(frozen=True)
class MyCall:
    """``MyCallEntry``: one transcript on a call the consultant was on, with that call's facts."""

    transcript_id: str
    call_id: str
    called_on: str
    """As recorded, ``yyyy-MM-ddTHH:mm:ss`` with no zone (``AsRecordedDateTime``). Never parsed."""
    direction: str
    duration_seconds: int
    client_display_name: str | None
    client_number: str | None
    """Masked by CRM to the last 4 digits."""


@dataclass(frozen=True)
class MyCalls:
    """``MyCallsResult``. ``calls`` is newest first and empty when either flag is false."""

    from_date: date
    to_date: date
    transcripts_enabled: bool
    consultant_linked: bool
    calls: tuple[MyCall, ...]


@dataclass(frozen=True)
class MyCallTranscript:
    """``MyCallTranscriptResult``. ``body`` is exactly as stored; null when ``not_available``."""

    call: MyCall
    transcript_status: TranscriptStatus
    language_code: str | None
    transcribed_on: str | None
    word_count: int | None
    body: str | None

    def __repr__(self) -> str:  # the text never reaches a log line or a traceback's locals
        size = None if self.body is None else len(self.body)
        return (
            f"MyCallTranscript(transcript_id={self.call.transcript_id!r}, "
            f"transcript_status={self.transcript_status!r}, body_length={size})"
        )


class CrmClient(Protocol):
    """The two reads. Implemented by :class:`~pulseiq_agents.platform.crm.live.LiveCrmClient`
    and :class:`~pulseiq_agents.platform.crm.fake.FakeCrmClient`, chosen by configuration."""

    async def my_calls(self, caller: CrmCaller, from_date: date, to_date: date) -> MyCalls:
        """``callTypeRegisterMyCalls``. Writes nothing in CRM."""
        ...

    async def my_call_transcript(self, caller: CrmCaller, transcript_id: str) -> MyCallTranscript:
        """``callTypeRegisterMyCallTranscript``. A 200 with text writes one transcript view-log
        row in CRM, so call it only when a consultant opens a call, when a summary is started,
        and once when one finishes; never on a timer (X58)."""
        ...

    async def aclose(self) -> None:
        """Release connections."""
        ...


# --- What CRM did, when it did not answer 200 ---------------------------------------------------


class CrmError(Exception):
    """Base of the CRM read failures. The message is for the log and never holds client words."""


class CrmUnavailableError(CrmError):
    """CRM could not be reached, timed out, answered 5xx, answered 403 (which ``caller``'s own
    check should make impossible), or sent a reply that is not the contract's shape.

    ``reason`` is a short code for the log: ``connect``, ``timeout``, ``status_5xx``,
    ``status_403``, ``status_400``, ``status_other``, ``bad_reply``. ``crm_type`` is CRM's Problem
    Details ``type``, when it sent one (logged for a 403, X67)."""

    def __init__(self, reason: str, *, status: int | None = None, crm_type: str | None = None):
        super().__init__(f"CRM read failed: {reason}")
        self.reason = reason
        self.status = status
        self.crm_type = crm_type


class CrmTokenRefusedError(CrmError):
    """CRM answered 401: it refused the consultant's token."""


class CrmTooManyRequestsError(CrmError):
    """CRM answered 429. ``retry_after`` is its ``Retry-After`` in seconds, when it sent one."""

    def __init__(self, retry_after: int | None) -> None:
        super().__init__("CRM answered 429")
        self.retry_after = retry_after


class CrmNotFoundError(CrmError):
    """CRM answered 404 on the transcript read: not the consultant's call, no such transcript, a
    consultant not tied to the phone system, or transcripts switched off. One answer for all."""


class CrmRangeRefusedError(CrmError):
    """CRM answered 400 on the calls list: the range is over its maximum, or holds more
    transcripts than its limit (``urn:nova:calltyperegister:range-too-large``)."""

    def __init__(self, too_many_calls: bool) -> None:
        super().__init__("CRM refused the date range")
        self.too_many_calls = too_many_calls
