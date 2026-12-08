"""The CRM client (M1-S1 task 3): the live client against a stand-in that speaks CRM contract
0.6.1 (``httpx.MockTransport``, no network), the fake's own-calls rules, and the configuration
switch between them."""

from __future__ import annotations

import asyncio
import io
import json
from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import Any

import httpx
import pytest

from pulseiq_agents.platform.config import CrmServiceSettings, load_settings
from pulseiq_agents.platform.crm import (
    CrmCaller,
    CrmNotFoundError,
    CrmRangeRefusedError,
    CrmTokenRefusedError,
    CrmTooManyRequestsError,
    CrmUnavailableError,
    FakeCrmClient,
    LiveCrmClient,
    build_crm_client,
)
from pulseiq_agents.platform.crm.fake import FakeLeg, FakeTranscript, demo_calls
from pulseiq_agents.platform.errors import ConfigurationError
from tests.conftest import settings_document, write_settings

BASE = "http://crm.test"
TOKEN = "header.payload.signature"
TRANSCRIPT_ID = "4a9c1e83-6d2b-4f70-b5a1-9e3c7d0f2b18"
SECRET_WORDS = "Zanzibar honeymoon for Philippa Quist"  # client words that must never be logged

CALLER = CrmCaller(
    token=TOKEN,
    tenant_id="STUK",
    company_code="STUK",
    branch_code="UK",
    user_id="AWALSH",
    browser_locale="en-GB",
    browser_timezone="Europe/London",
    ip_address="203.0.113.42",
    correlation_id="0193e0a6-7b5c-7d2e-9f1a-2b3c4d5e6f70",
)

ENTRY: dict[str, Any] = {
    "transcript_id": TRANSCRIPT_ID,
    "call_id": "5d1a9c3e-8b2f-4c7d-a6e1-3f9b0d2c7e14",
    "called_on": "2026-12-04T09:53:52",
    "direction": "in",
    "duration_seconds": 911,
    "client_display_name": None,
    "client_number": "+44 ••• ••• 0142",
}
MY_CALLS: dict[str, Any] = {
    "from_date": "2026-11-10",
    "to_date": "2026-12-08",
    "transcripts_enabled": True,
    "consultant_linked": True,
    "calls": [ENTRY],
}
TRANSCRIPT: dict[str, Any] = {
    **ENTRY,
    "transcript_status": "available",
    "language_code": "en",
    "transcribed_on": "2026-12-04T10:21:07",
    "word_count": 5,
    "body": SECRET_WORDS,
}

Handler = Callable[[httpx.Request], httpx.Response]


def _client(handler: Handler) -> LiveCrmClient:
    return LiveCrmClient(BASE, httpx.AsyncClient(transport=httpx.MockTransport(handler)), 5)


def _json(status: int, body: Any, headers: dict[str, str] | None = None) -> Handler:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, json=body, headers=headers)

    return handler


def _my_calls(handler: Handler) -> Any:
    return asyncio.run(_client(handler).my_calls(CALLER, date(2026, 11, 10), date(2026, 12, 8)))


def _transcript(handler: Handler) -> Any:
    return asyncio.run(_client(handler).my_call_transcript(CALLER, TRANSCRIPT_ID))


# --- The live client ----------------------------------------------------------------------------


def test_my_calls_posts_the_context_and_the_range_with_the_users_token() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=MY_CALLS)

    result = _my_calls(handler)

    request = seen[0]
    assert request.method == "POST"
    assert str(request.url) == BASE + "/api/v1/calltyperegister/my-calls"
    assert request.headers["Authorization"] == f"Bearer {TOKEN}"
    assert request.headers["X-Correlation-ID"] == CALLER.correlation_id
    assert json.loads(request.content) == {
        **CALLER.context(),
        "from_date": "2026-11-10",
        "to_date": "2026-12-08",
    }
    assert result.consultant_linked is True
    assert result.transcripts_enabled is True
    assert [c.transcript_id for c in result.calls] == [TRANSCRIPT_ID]
    assert result.calls[0].client_number == "+44 ••• ••• 0142"
    assert result.calls[0].called_on == "2026-12-04T09:53:52"


def test_the_transcript_read_posts_the_id_and_returns_the_text_exactly_as_sent() -> None:
    seen: list[httpx.Request] = []
    body = "  Two spaces first,\r\nthen a line break 🎉 and trailing space "

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={**TRANSCRIPT, "body": body})

    result = _transcript(handler)

    assert str(seen[0].url) == BASE + "/api/v1/calltyperegister/my-calls/transcript"
    assert json.loads(seen[0].content) == {**CALLER.context(), "transcript_id": TRANSCRIPT_ID}
    assert result.body == body
    assert result.transcript_status == "available"
    assert result.call.call_id == ENTRY["call_id"]
    assert result.language_code == "en"


def test_not_available_comes_back_with_its_fields_null() -> None:
    nulls = {"language_code": None, "transcribed_on": None, "word_count": None, "body": None}
    result = _transcript(_json(200, {**TRANSCRIPT, "transcript_status": "not_available", **nulls}))

    assert result.transcript_status == "not_available"
    assert result.body is None


def test_fields_crm_adds_later_are_ignored() -> None:
    result = _my_calls(_json(200, {**MY_CALLS, "calls": [{**ENTRY, "new": 1}], "extra": True}))

    assert len(result.calls) == 1


@pytest.mark.parametrize(
    ("status", "body", "headers", "error", "check"),
    [
        (401, {"type": "about:blank"}, None, CrmTokenRefusedError, None),
        (429, {}, {"Retry-After": "17"}, CrmTooManyRequestsError, ("retry_after", 17)),
        (429, {}, None, CrmTooManyRequestsError, ("retry_after", None)),
        (500, {}, None, CrmUnavailableError, ("reason", "status_5xx")),
        (503, {}, None, CrmUnavailableError, ("reason", "status_5xx")),
        (403, {"type": "about:blank"}, None, CrmUnavailableError, ("reason", "status_403")),
        (404, {}, None, CrmNotFoundError, None),
        (400, {}, None, CrmUnavailableError, ("reason", "status_400")),
        (418, {}, None, CrmUnavailableError, ("reason", "status_other")),
    ],
)
def test_how_the_transcript_read_fails(
    status: int,
    body: Any,
    headers: dict[str, str] | None,
    error: type[Exception],
    check: tuple[str, Any] | None,
) -> None:
    with pytest.raises(error) as raised:
        _transcript(_json(status, body, headers))

    if check is not None:
        assert getattr(raised.value, check[0]) == check[1]


@pytest.mark.parametrize(
    ("body", "too_many"),
    [
        ({"type": "urn:nova:calltyperegister:range-too-large", "status": 400}, True),
        ({"title": "Validation failed", "status": 400, "errors": {"to_date": ["x"]}}, False),
    ],
)
def test_both_400_forms_of_the_calls_list_are_a_refused_range(body: Any, too_many: bool) -> None:
    with pytest.raises(CrmRangeRefusedError) as raised:
        _my_calls(_json(400, body))

    assert raised.value.too_many_calls is too_many


def test_a_404_on_the_calls_list_is_not_expected_and_counts_as_unavailable() -> None:
    with pytest.raises(CrmUnavailableError) as raised:
        _my_calls(_json(404, {}))

    assert raised.value.reason == "status_other"


@pytest.mark.parametrize(
    ("failure", "reason"),
    [
        (httpx.ConnectTimeout("t"), "timeout"),
        (httpx.ReadTimeout("t"), "timeout"),
        (httpx.ConnectError("refused"), "connect"),
        (httpx.RemoteProtocolError("closed"), "connect"),
    ],
)
def test_crm_down_is_unavailable(failure: Exception, reason: str) -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        raise failure

    with pytest.raises(CrmUnavailableError) as raised:
        _my_calls(handler)

    assert raised.value.reason == reason


@pytest.mark.parametrize(
    "reply",
    [
        {**TRANSCRIPT, "transcript_status": "maybe"},
        {**TRANSCRIPT, "transcript_id": "not-a-uuid"},
        {**TRANSCRIPT, "called_on": "2026-12-04 09:53"},
        {**TRANSCRIPT, "duration_seconds": "911"},
        {**TRANSCRIPT, "body": None},  # available, but no text
        {key: value for key, value in TRANSCRIPT.items() if key != "body"},
        ["not", "an", "object"],
    ],
)
def test_a_reply_not_in_the_contracts_shape_is_unavailable(reply: Any) -> None:
    with pytest.raises(CrmUnavailableError) as raised:
        _transcript(_json(200, reply))

    assert raised.value.reason == "bad_reply"


def test_a_reply_that_is_not_json_is_unavailable() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="<html>proxy error</html>")

    with pytest.raises(CrmUnavailableError):
        _my_calls(handler)


def test_no_client_words_or_token_reach_the_log_when_a_read_fails(
    captured_logs: io.StringIO,
) -> None:
    replies = [
        _json(200, {**TRANSCRIPT, "transcript_status": SECRET_WORDS}),
        _json(200, {**TRANSCRIPT, "called_on": SECRET_WORDS}),
        _json(403, {"type": SECRET_WORDS, "detail": SECRET_WORDS}),
        _json(500, {"detail": SECRET_WORDS}),
    ]
    for reply in replies:
        with pytest.raises(CrmUnavailableError):
            _transcript(reply)

    logged = captured_logs.getvalue()
    assert "CRM" in logged  # the failures were logged
    assert "Zanzibar" not in logged
    assert TOKEN not in logged


def test_crms_problem_type_is_logged_on_a_403(captured_logs: io.StringIO) -> None:
    with pytest.raises(CrmUnavailableError) as raised:
        _transcript(_json(403, {"type": "urn:nova:calltyperegister:some-type"}))

    assert raised.value.crm_type == "urn:nova:calltyperegister:some-type"
    assert "urn:nova:calltyperegister:some-type" in captured_logs.getvalue()


def test_the_caller_and_transcript_never_show_the_token_or_text_in_their_repr() -> None:
    result = _transcript(_json(200, TRANSCRIPT))

    assert TOKEN not in repr(CALLER)
    assert "Zanzibar" not in repr(result)


# --- The fake -----------------------------------------------------------------------------------


def _leg(user: str, called_on: str, call_id: str = "c1") -> FakeLeg:
    return FakeLeg(user, call_id, called_on, "in", 60, "Mr J Example", "+44 ••• ••• 4417")


def _fake(**kwargs: Any) -> FakeCrmClient:
    transcripts = [
        FakeTranscript(
            "00000000-0000-7000-8000-000000000001", (_leg("AWALSH", "2026-12-07T10:00:00"),), "mine"
        ),
        FakeTranscript(
            "00000000-0000-7000-8000-000000000002",
            (_leg("BOTHER", "2026-12-07T11:00:00"),),
            "not mine",
        ),
        FakeTranscript(
            "00000000-0000-7000-8000-000000000003",
            (
                _leg("AWALSH", "2026-12-06T09:00:00", "leg-1"),
                _leg("BOTHER", "2026-12-06T09:05:00", "leg-2"),
                _leg("awalsh", "2026-12-06T09:10:00", "leg-3"),
            ),
            "transferred back to me",
        ),
        FakeTranscript(
            "00000000-0000-7000-8000-000000000004",
            (_leg("AWALSH", "2026-11-01T09:00:00"),),
            "too old",
        ),
    ]
    return FakeCrmClient(transcripts=transcripts, **kwargs)


def _list(
    fake: FakeCrmClient, start: date = date(2026, 12, 1), end: date = date(2026, 12, 8)
) -> Any:
    return asyncio.run(fake.my_calls(CALLER, start, end))


def _open(fake: FakeCrmClient, transcript_id: str) -> Any:
    return asyncio.run(fake.my_call_transcript(CALLER, transcript_id))


def test_the_fake_lists_only_the_users_calls_in_the_range_newest_first_one_per_transcript() -> None:
    result = _list(_fake())

    assert [c.transcript_id[-1] for c in result.calls] == ["1", "3"]
    assert result.calls[1].call_id == "leg-3"  # the latest leg the user was on


def test_the_fake_answers_404_alike_for_someone_elses_call_and_an_unknown_one() -> None:
    fake = _fake()
    for transcript_id in (
        "00000000-0000-7000-8000-000000000002",
        "00000000-0000-7000-8000-000000000099",
    ):
        with pytest.raises(CrmNotFoundError):
            _open(fake, transcript_id)
    assert fake.view_log == []


def test_the_fake_writes_one_view_log_row_per_read_with_text_and_none_for_not_available() -> None:
    fake = _fake()
    _open(fake, "00000000-0000-7000-8000-000000000001")
    _open(fake, "00000000-0000-7000-8000-000000000001")
    fake.withdraw("00000000-0000-7000-8000-000000000003")
    withdrawn = _open(fake, "00000000-0000-7000-8000-000000000003")

    assert withdrawn.transcript_status == "not_available"
    assert withdrawn.body is None
    assert fake.view_log == [("AWALSH", "00000000-0000-7000-8000-000000000001")] * 2
    assert [c.transcript_id[-1] for c in _list(fake).calls] == ["1"]  # no text: not listed


def test_the_fake_passes_on_not_linked_and_transcripts_off_with_an_empty_list() -> None:
    unlinked = _list(_fake(unlinked_users=frozenset({"awalsh"})))
    off = _list(_fake(transcripts_enabled=False))

    assert (unlinked.consultant_linked, unlinked.transcripts_enabled, unlinked.calls) == (
        False,
        True,
        (),
    )
    assert (off.consultant_linked, off.transcripts_enabled, off.calls) == (True, False, ())
    with pytest.raises(CrmNotFoundError):
        _open(_fake(transcripts_enabled=False), "00000000-0000-7000-8000-000000000001")


@pytest.mark.parametrize(
    ("start", "end", "too_many"),
    [
        (date(2026, 11, 7), date(2026, 12, 8), False),  # 32 days, counting both end days
        (date(2026, 12, 8), date(2026, 12, 7), False),
    ],
)
def test_the_fake_refuses_a_range_over_the_maximum_or_backwards(
    start: date, end: date, too_many: bool
) -> None:
    with pytest.raises(CrmRangeRefusedError) as raised:
        _list(_fake(), start, end)

    assert raised.value.too_many_calls is too_many


def test_the_fake_allows_exactly_the_maximum_range() -> None:
    result = _list(_fake(), date(2026, 11, 8), date(2026, 12, 8))  # 31 days, both ends counted

    assert len(result.calls) == 2


def test_the_fake_refuses_a_range_holding_too_many_calls() -> None:
    with pytest.raises(CrmRangeRefusedError) as raised:
        _list(_fake(max_rows=1))

    assert raised.value.too_many_calls is True


def test_the_fake_raises_the_failure_it_is_given_and_records_the_token() -> None:
    fake = _fake(failures={"my_calls": CrmUnavailableError("connect")})

    with pytest.raises(CrmUnavailableError):
        _list(fake)
    assert fake.tokens_seen == [TOKEN]
    assert fake.requests == [("my_calls", "AWALSH")]


def test_the_demo_calls_include_an_emoji_a_transfer_a_short_call_and_another_language() -> None:
    calls = demo_calls(date(2026, 12, 8))

    assert any(any(ord(ch) > 0xFFFF for ch in t.body or "") for t in calls)
    assert any(len(t.legs) > 1 for t in calls)
    assert any(len((t.body or "").split()) < 40 for t in calls)
    assert any(t.language_code not in (None, "en") for t in calls)
    assert any(t.legs[0].client_display_name is None for t in calls)


# --- Configuration ------------------------------------------------------------------------------


def test_crm_service_settings_are_read_and_live_mode_needs_a_base_url(tmp_path: Path) -> None:
    document = settings_document(CrmService={"Mode": "Live", "BaseUrl": "http://localhost:6204/"})
    settings = load_settings(write_settings(tmp_path, document), {})

    assert settings.crm_service.base_url == "http://localhost:6204"
    assert isinstance(build_crm_client(settings.crm_service, httpx.AsyncClient()), LiveCrmClient)
    with pytest.raises(ConfigurationError, match="CrmService:BaseUrl is required"):
        build_crm_client(CrmServiceSettings(mode="Live"), httpx.AsyncClient())
    assert isinstance(
        build_crm_client(CrmServiceSettings(mode="Fake"), httpx.AsyncClient()), FakeCrmClient
    )


def test_a_crm_base_url_that_is_not_http_stops_the_service(tmp_path: Path) -> None:
    document = settings_document(CrmService={"BaseUrl": "localhost:6204"})

    with pytest.raises(ConfigurationError, match="crmservice"):
        load_settings(write_settings(tmp_path, document), {})


def test_without_a_crm_service_section_the_s0_settings_still_load(tmp_path: Path) -> None:
    settings = load_settings(write_settings(tmp_path, settings_document()), {})

    assert settings.crm_service.mode == "Live"
    assert settings.crm_service.base_url is None
