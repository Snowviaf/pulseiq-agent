"""The live CRM client: calls Nova.CRM.Api over HTTP with the consultant's own token.

* ``{CrmService:BaseUrl}/api/v1/calltyperegister/my-calls`` and ``.../my-calls/transcript``,
  POST, JSON, ``Authorization: Bearer <the token as received>`` and ``X-Correlation-ID``.
* The body is the seven RequestContext fields as the browser sent them, plus the read's own
  fields (CRM contract 0.6.1, ``MyCallsRequest`` and ``MyCallTranscriptRequest``).
* A 200 is checked against the contract's shape; anything else is "unavailable" (``bad_reply``).
* Nothing CRM sends is logged: only the operation, the status, a reason code and, on a 403, CRM's
  Problem Details ``type`` (expert ruling X67).
"""

from __future__ import annotations

import logging
from datetime import date
from typing import Any, Literal

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from pulseiq_agents.platform.crm.models import (
    CrmCaller,
    CrmNotFoundError,
    CrmRangeRefusedError,
    CrmTokenRefusedError,
    CrmTooManyRequestsError,
    CrmUnavailableError,
    MyCall,
    MyCalls,
    MyCallTranscript,
)
from pulseiq_agents.platform.logs import error_fields

MY_CALLS_PATH = "/api/v1/calltyperegister/my-calls"
MY_CALL_TRANSCRIPT_PATH = "/api/v1/calltyperegister/my-calls/transcript"
RANGE_TOO_LARGE_TYPE = "urn:nova:calltyperegister:range-too-large"

_AS_RECORDED = r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}$"
_UUID = r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"

_log = logging.getLogger(__name__)


class _Entry(BaseModel):
    """``MyCallEntry``. Fields CRM may add later are ignored, not refused."""

    model_config = ConfigDict(extra="ignore", strict=True)

    transcript_id: str = Field(pattern=_UUID)
    call_id: str = Field(max_length=40)
    called_on: str = Field(pattern=_AS_RECORDED)
    direction: str
    duration_seconds: int = Field(ge=0)
    client_display_name: str | None
    client_number: str | None

    def to_call(self) -> MyCall:
        return MyCall(**self.model_dump())


class _MyCallsResult(BaseModel):
    model_config = ConfigDict(extra="ignore")

    from_date: date
    to_date: date
    transcripts_enabled: bool = Field(strict=True)
    consultant_linked: bool = Field(strict=True)
    calls: list[_Entry]


class _TranscriptResult(_Entry):
    transcript_status: Literal["available", "not_available"]
    language_code: str | None
    transcribed_on: str | None = Field(pattern=_AS_RECORDED)
    word_count: int | None = Field(ge=0)
    body: str | None

    def __repr__(self) -> str:
        return f"_TranscriptResult(transcript_id={self.transcript_id!r})"


class LiveCrmClient:
    """See the module docstring. One instance for the process; it owns no connection of its own
    beyond the shared ``httpx.AsyncClient`` it is given."""

    def __init__(self, base_url: str, http_client: httpx.AsyncClient, timeout_seconds: float):
        self._base_url = base_url.rstrip("/")
        self._http = http_client
        self._timeout = httpx.Timeout(timeout_seconds)

    async def my_calls(self, caller: CrmCaller, from_date: date, to_date: date) -> MyCalls:
        body = {
            **caller.context(),
            "from_date": from_date.isoformat(),
            "to_date": to_date.isoformat(),
        }
        response = await self._post("my_calls", MY_CALLS_PATH, caller, body)
        if response.status_code == 400:
            crm_type = _problem_type(response)
            _log.info("CRM refused the date range", extra={"crm_type": crm_type})
            raise CrmRangeRefusedError(too_many_calls=crm_type == RANGE_TOO_LARGE_TYPE)
        self._raise_for_status("my_calls", response)
        result = self._parse("my_calls", _MyCallsResult, response)
        return MyCalls(
            from_date=result.from_date,
            to_date=result.to_date,
            transcripts_enabled=result.transcripts_enabled,
            consultant_linked=result.consultant_linked,
            calls=tuple(entry.to_call() for entry in result.calls),
        )

    async def my_call_transcript(self, caller: CrmCaller, transcript_id: str) -> MyCallTranscript:
        body = {**caller.context(), "transcript_id": transcript_id}
        response = await self._post("my_call_transcript", MY_CALL_TRANSCRIPT_PATH, caller, body)
        if response.status_code == 404:
            raise CrmNotFoundError("CRM answered 404")
        self._raise_for_status("my_call_transcript", response)
        result = self._parse("my_call_transcript", _TranscriptResult, response)
        if result.transcript_status == "available" and result.body is None:
            _log.warning(
                "CRM reply not usable",
                extra={"crm_operation": "my_call_transcript", "reason": "available_without_body"},
            )
            raise CrmUnavailableError("bad_reply", status=200)
        return MyCallTranscript(
            call=MyCall(**result.model_dump(include=set(_Entry.model_fields))),
            transcript_status=result.transcript_status,
            language_code=result.language_code,
            transcribed_on=result.transcribed_on,
            word_count=result.word_count,
            body=result.body,
        )

    async def aclose(self) -> None:
        """The shared client is closed by its owner (``Services.close``)."""

    async def _post(
        self, operation: str, path: str, caller: CrmCaller, body: dict[str, Any]
    ) -> httpx.Response:
        try:
            return await self._http.post(
                self._base_url + path,
                json=body,
                headers={
                    "Authorization": f"Bearer {caller.token}",
                    "X-Correlation-ID": caller.correlation_id,
                    "Accept": "application/json",
                },
                timeout=self._timeout,
            )
        except httpx.TimeoutException as error:
            _log.warning(
                "CRM did not answer in time",
                extra={"crm_operation": operation, "reason": "timeout", **error_fields(error)},
            )
            raise CrmUnavailableError("timeout") from None
        except httpx.HTTPError as error:
            _log.warning(
                "CRM could not be reached",
                extra={"crm_operation": operation, "reason": "connect", **error_fields(error)},
            )
            raise CrmUnavailableError("connect") from None

    @staticmethod
    def _raise_for_status(operation: str, response: httpx.Response) -> None:
        status = response.status_code
        if status == 200:
            return
        if status == 401:
            _log.info("CRM refused the token", extra={"crm_operation": operation, "status": status})
            raise CrmTokenRefusedError("CRM answered 401")
        if status == 429:
            raise CrmTooManyRequestsError(_retry_after(response))
        reason = (
            "status_5xx"
            if status >= 500
            else "status_403"
            if status == 403
            else "status_400"
            if status == 400
            else "status_other"
        )
        crm_type = _problem_type(response)
        _log.warning(
            "CRM read failed",
            extra={
                "crm_operation": operation,
                "status": status,
                "reason": reason,
                "crm_type": crm_type,
            },
        )
        raise CrmUnavailableError(reason, status=status, crm_type=crm_type)

    @staticmethod
    def _parse[T: BaseModel](operation: str, model: type[T], response: httpx.Response) -> T:
        try:
            return model.model_validate_json(response.content)
        except ValidationError as error:
            # The field names only: never the values, which can be client words.
            fields = sorted(
                {".".join(str(p) for p in problem["loc"]) for problem in error.errors()}
            )
            _log.warning(
                "CRM reply not usable",
                extra={
                    "crm_operation": operation,
                    "reason": "bad_reply",
                    "invalid_fields": ",".join(fields)[:500],
                },
            )
            raise CrmUnavailableError("bad_reply", status=response.status_code) from None


def _problem_type(response: httpx.Response) -> str | None:
    """CRM's Problem Details ``type``, if the body is one. Only a URN-like code is kept."""
    try:
        document = response.json()
    except ValueError:
        return None
    value = document.get("type") if isinstance(document, dict) else None
    if isinstance(value, str) and len(value) <= 200 and value.isascii() and " " not in value:
        return value
    return None


def _retry_after(response: httpx.Response) -> int | None:
    value = response.headers.get("Retry-After", "").strip()
    return int(value) if value.isdigit() else None
