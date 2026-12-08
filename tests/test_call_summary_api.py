"""The five call-summary operations (M1-S1 task 6), with the CRM fake, the in-memory summary store
and a scripted model: no network, no database, no model key."""

from __future__ import annotations

import io
import json
import time
from collections.abc import Callable, Iterator
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from pydantic_ai.exceptions import ModelServerError

from pulseiq_agents.api.app import create_app
from pulseiq_agents.platform.config import Settings, load_settings
from pulseiq_agents.platform.crm import (
    CrmTokenRefusedError,
    CrmTooManyRequestsError,
    CrmUnavailableError,
    FakeCrmClient,
)
from pulseiq_agents.platform.crm.fake import FakeLeg, FakeTranscript
from pulseiq_agents.platform.db.interface import SummaryRecord
from pulseiq_agents.platform.ids import new_id
from pulseiq_agents.platform.services import Services
from tests.conftest import settings_document, write_settings
from tests.fakes import InMemoryRunStore, InMemorySummaryStore
from tests.models import ScriptedModel
from tests.support import SettableClock, make_services, make_token

USER = "RJHA"
OTHER = "BOTHER"
TODAY = datetime.now(UTC).date()
LONG = "00000000-0000-7000-8000-000000000001"  # long call, with an emoji
SHORT = "00000000-0000-7000-8000-000000000002"  # under 40 words
OTHERS = "00000000-0000-7000-8000-000000000003"  # another consultant's call
OLDER = "00000000-0000-7000-8000-000000000004"  # yesterday
MADE_UP = "00000000-0000-7000-8000-0000000000ff"

TEXT = (
    "Good morning, Example Travel, Anna speaking 🎉. Hello, yes, we were thinking Kerala for "
    "about two weeks over Easter, it's the two of us and the two kids. Lovely. Do you have a "
    "budget in mind? Around nine thousand pounds all in, but that's a rough figure. My worry is "
    "the heat in April. I'll send you two outlines by Friday. Perfect, thank you so much."
)
CLIENT_WORDS = ("Kerala", "Easter", "nine thousand", "Anna speaking", "Mr J Example")
REPLY = json.dumps(
    {
        "headline": "Family of four, two weeks in Kerala over Easter",
        "sections": [
            {"section_code": "customer_intent", "state_code": "mentioned", "items": [
                {"text": "Two weeks in Kerala.", "quotes": ["we were thinking Kerala"]}]},
            {"section_code": "budget", "state_code": "mentioned", "items": [
                {"text": "About nine thousand pounds.", "quotes": ["nine grand"]}]},
        ],
    }
)  # fmt: skip


def _leg(user: str, days_ago: int, call_id: str) -> FakeLeg:
    return FakeLeg(
        user,
        call_id,
        f"{(TODAY - timedelta(days=days_ago)).isoformat()}T10:00:00",
        "in",
        600,
        "Mr J Example",
        "+44 ••• ••• 4417",
    )


def _fake_crm() -> FakeCrmClient:
    return FakeCrmClient(
        transcripts=[
            FakeTranscript(LONG, (_leg(USER, 0, "c-long"),), TEXT),
            FakeTranscript(SHORT, (_leg(USER, 0, "c-short"),), "Sorry, wrong number. Bye."),
            FakeTranscript(OTHERS, (_leg(OTHER, 0, "c-other"),), TEXT),
            FakeTranscript(OLDER, (_leg(USER, 1, "c-older"),), TEXT, language_code="fr"),
        ]
    )


@dataclass
class World:
    client: TestClient
    services: Services
    crm: FakeCrmClient
    summaries: InMemorySummaryStore
    runs: InMemoryRunStore
    model: ScriptedModel
    clock: SettableClock

    def post(self, path: str, token: str | None = None, **fields: Any) -> Any:
        body = {
            "tenant_id": "STUK",
            "company_code": "STUK",
            "branch_code": "UK",
            "user_id": USER,
            "browser_locale": "en-GB",
            "browser_timezone": "Europe/London",
            "ip_address": "203.0.113.42",
            **fields,
        }
        headers = {"Authorization": f"Bearer {token or make_token(sub=USER)}"}
        return self.client.post(f"/api/v1/call-summary/{path}", json=body, headers=headers)

    def wait_idle(self, seconds: float = 10) -> None:
        background = self.client.app.state.background_summaries  # type: ignore[attr-defined]
        deadline = time.monotonic() + seconds
        while background.running and time.monotonic() < deadline:
            time.sleep(0.02)
        assert background.running == 0, "background summaries did not finish"

    def row(self, transcript_id: str) -> SummaryRecord | None:
        return self.summaries.get_summary("STUK", UUID(transcript_id))


def _settings(tmp_path: Path, **call_summary: Any) -> Settings:
    document = settings_document(
        CallSummary={"SummariesEnabled": True, **call_summary}, CrmService={"Mode": "Fake"}
    )
    return load_settings(write_settings(tmp_path, document), {})


WorldFactory = Callable[..., World]


@pytest.fixture
def make_world() -> Iterator[WorldFactory]:
    """Builds worlds that stay open until the test ends (each has its own TestClient)."""
    with ExitStack() as stack:

        def make(settings: Settings, model: ScriptedModel | None = None) -> World:
            return stack.enter_context(contextmanager(_world)(settings, model))

        yield make


@pytest.fixture
def world(tmp_path: Path, make_world: WorldFactory) -> World:
    return make_world(_settings(tmp_path))


def _world(settings: Settings, model: ScriptedModel | None = None) -> Iterator[World]:
    crm, summaries, runs = _fake_crm(), InMemorySummaryStore(), InMemoryRunStore()
    model = model or ScriptedModel(reply=REPLY)
    clock = SettableClock()
    services = make_services(
        settings, clock=clock, store=runs, model=model, summary_store=summaries, crm=crm
    )
    with TestClient(create_app(services)) as client:
        yield World(client, services, crm, summaries, runs, model, clock)


def _list(world: World, **fields: Any) -> Any:
    defaults = {"from_date": (TODAY - timedelta(days=6)).isoformat(), "to_date": TODAY.isoformat()}
    return world.post("calls", **{**defaults, **fields})


def _browser_substring(text: str, start: int, end: int) -> str:
    return text.encode("utf-16-le")[2 * start : 2 * end].decode("utf-16-le")


# --- config, and summaries switched off ---------------------------------------------------------


def test_config_returns_the_screen_settings(world: World) -> None:
    answer = world.post("config")

    assert answer.status_code == 200
    assert answer.json() == {
        "summaries_enabled": True,
        "default_range_days": 7,
        "max_range_days": 31,
        "default_page_size": 25,
        "in_progress_refresh_seconds": 20,
    }


def test_with_summaries_off_config_says_so_and_the_other_four_are_404(
    tmp_path: Path, make_world: WorldFactory
) -> None:
    settings = load_settings(write_settings(tmp_path, settings_document()), {})
    off = make_world(settings)

    assert off.post("config").json()["summaries_enabled"] is False
    for path, fields in [
        ("calls", {"from_date": TODAY.isoformat(), "to_date": TODAY.isoformat()}),
        ("calls/detail", {"transcript_id": LONG}),
        ("calls/status", {"transcript_id": LONG}),
        ("calls/summarise", {"transcript_id": LONG}),
    ]:
        answer = off.post(path, **fields)
        assert answer.status_code == 404, path
        assert answer.json()["type"] == "about:blank"
    assert off.crm.requests == []


def test_a_token_for_another_tenant_is_403_on_every_route(world: World) -> None:
    token = make_token(sub=USER, tenant_id="OTHER")
    for path in ("config", "calls", "calls/detail", "calls/status", "calls/summarise"):
        answer = world.post(path, token=token, transcript_id=LONG)
        assert answer.status_code == 403, path
    assert world.crm.requests == []


# --- the calls list -----------------------------------------------------------------------------


def test_the_list_shows_own_calls_newest_first_with_status_and_counts(world: World) -> None:
    answer = _list(world)

    assert answer.status_code == 200
    page = answer.json()
    assert [row["transcript_id"] for row in page["rows"]] == [LONG, SHORT, OLDER]
    assert {row["summary_status_code"] for row in page["rows"]} == {"pending"}
    assert all(row["can_summarise_ind"] for row in page["rows"])
    assert page["counts"] == [
        {"summary_status_code": "ready", "call_count": 0},
        {"summary_status_code": "summarising", "call_count": 0},
        {"summary_status_code": "pending", "call_count": 3},
        {"summary_status_code": "failed", "call_count": 0},
    ]
    assert (page["total_rows"], page["page_number"], page["total_pages"]) == (3, 1, 1)
    assert (page["consultant_linked"], page["transcripts_enabled"]) == (True, True)
    assert world.crm.view_log == []  # listing reads no text


def test_the_list_forwards_the_users_token_and_context_unchanged(world: World) -> None:
    token = make_token(sub=USER)
    world.post(
        "calls",
        token=token,
        from_date=TODAY.isoformat(),
        to_date=TODAY.isoformat(),
    )

    assert world.crm.tokens_seen == [token]
    assert world.crm.contexts_seen[0]["branch_code"] == "UK"
    assert world.crm.contexts_seen[0]["ip_address"] == "203.0.113.42"


def test_the_filter_counts_and_pages(world: World) -> None:
    _summarise_and_wait(world, LONG)

    page = _list(world, summary_status_code="pending", page_size=1, page_number=2).json()

    assert [row["transcript_id"] for row in page["rows"]] == [OLDER]
    assert (page["total_rows"], page["total_pages"]) == (2, 2)
    assert {c["summary_status_code"]: c["call_count"] for c in page["counts"]} == {
        "ready": 1, "summarising": 0, "pending": 2, "failed": 0,
    }  # fmt: skip


def test_a_ready_row_carries_its_headline_and_warning_count(world: World) -> None:
    _summarise_and_wait(world, LONG)

    row = next(r for r in _list(world).json()["rows"] if r["transcript_id"] == LONG)

    assert row["summary_status_code"] == "ready"
    assert row["headline"] == "Family of four, two weeks in Kerala over Easter"
    assert row["warning_count"] == 1  # the budget quote was not found
    assert row["can_summarise_ind"] is False


def test_absent_page_size_means_the_default_page_size(
    tmp_path: Path, make_world: WorldFactory
) -> None:
    small = make_world(_settings(tmp_path, DefaultPageSize=2))

    page = _list(small).json()

    assert (len(page["rows"]), page["total_pages"]) == (2, 2)


@pytest.mark.parametrize(
    ("fields", "field"),
    [
        ({"from_date": (TODAY - timedelta(days=31)).isoformat()}, "to_date"),  # 32 days
        ({"from_date": TODAY.isoformat(), "to_date": (TODAY - timedelta(days=1)).isoformat()},
         "to_date"),
        ({"summary_status_code": "done"}, "summary_status_code"),
    ],
)  # fmt: skip
def test_a_bad_range_or_filter_is_400_before_crm_is_called(
    world: World, fields: dict[str, str], field: str
) -> None:
    answer = _list(world, **fields)

    assert answer.status_code == 400
    assert list(answer.json()["errors"]) == [field]
    assert world.crm.requests == []


def test_a_range_crm_finds_too_large_is_400_on_to_date(world: World) -> None:
    world.crm.max_rows = 2

    answer = _list(world)

    assert answer.status_code == 400
    assert answer.json()["errors"] == {
        "to_date": ["This range holds too many calls. Choose a shorter range."]
    }


@pytest.mark.parametrize(
    ("flags", "linked", "enabled"),
    [
        ({"unlinked_users": frozenset({USER})}, False, True),
        ({"transcripts_enabled": False}, True, False),
    ],
)
def test_not_linked_and_transcripts_off_are_passed_on_not_shown_as_no_calls(
    world: World, flags: dict[str, Any], linked: bool, enabled: bool
) -> None:
    for name, value in flags.items():
        setattr(world.crm, name, value)

    page = _list(world).json()

    assert (page["consultant_linked"], page["transcripts_enabled"]) == (linked, enabled)
    assert page["rows"] == []
    assert all(count["call_count"] == 0 for count in page["counts"])


@pytest.mark.parametrize(
    ("failure", "status", "problem_type", "header"),
    [
        (CrmUnavailableError("timeout"), 502, "urn:nova:pulseiq-agents:crm-unavailable", None),
        (CrmUnavailableError("status_403", status=403), 502,
         "urn:nova:pulseiq-agents:crm-unavailable", None),
        (CrmTokenRefusedError(), 401, "about:blank",
         ("WWW-Authenticate", 'Bearer error="invalid_token"')),
        (CrmTooManyRequestsError(17), 429, "about:blank", ("Retry-After", "17")),
        (CrmTooManyRequestsError(None), 429, "about:blank", ("Retry-After", "30")),
    ],
)  # fmt: skip
def test_how_crm_failures_are_answered(
    world: World,
    failure: Exception,
    status: int,
    problem_type: str,
    header: tuple[str, str] | None,
) -> None:
    world.crm.failures = {"my_calls": failure, "my_call_transcript": failure}  # type: ignore[dict-item]

    for answer in (_list(world), world.post("calls/detail", transcript_id=LONG)):
        assert answer.status_code == status
        assert answer.json()["type"] == problem_type
        if header is not None:
            assert answer.headers[header[0]] == header[1]


# --- one call -----------------------------------------------------------------------------------


def test_opening_a_pending_call_returns_the_text_and_records_one_view(world: World) -> None:
    answer = world.post("calls/detail", transcript_id=LONG)

    assert answer.status_code == 200
    detail = answer.json()
    assert detail["summary_status_code"] == "pending"
    assert detail["can_summarise_ind"] is True
    assert (detail["summary"], detail["failure"]) == (None, None)
    assert detail["transcript"]["body"] == TEXT
    assert detail["transcript"]["transcript_status_code"] == "available"
    assert detail["call_id"] == "c-long"
    assert world.crm.view_log == [(USER, LONG)]


def test_another_consultants_call_and_a_made_up_one_are_the_same_404(world: World) -> None:
    others = world.post("calls/detail", transcript_id=OTHERS)
    made_up = world.post("calls/detail", transcript_id=MADE_UP)

    assert others.status_code == made_up.status_code == 404
    for key in ("type", "title", "detail"):
        assert others.json()[key] == made_up.json()[key]


def test_a_blank_branch_is_400_before_crm_is_called(world: World) -> None:
    for path in ("calls/detail", "calls/summarise"):
        answer = world.post(path, transcript_id=LONG, branch_code=" ")
        assert answer.status_code == 400
        assert list(answer.json()["errors"]) == ["branch_code"]
    assert world.crm.requests == []


def test_a_withdrawn_text_shows_not_available_and_cannot_be_summarised(world: World) -> None:
    world.crm.withdraw(LONG)

    detail = world.post("calls/detail", transcript_id=LONG).json()
    started = world.post("calls/summarise", transcript_id=LONG)

    assert detail["transcript"]["transcript_status_code"] == "not_available"
    assert detail["transcript"]["body"] is None
    assert detail["can_summarise_ind"] is False
    assert started.status_code == 409
    assert started.json()["type"] == "urn:nova:pulseiq-agents:summary-not-startable"
    assert world.row(LONG) is None  # nothing claimed


def test_a_ready_summary_has_evidence_positions_in_the_browsers_terms(world: World) -> None:
    _summarise_and_wait(world, LONG)

    detail = world.post("calls/detail", transcript_id=LONG).json()
    summary = detail["summary"]
    evidence = summary["sections"][0]["items"][0]["evidence"][0]

    assert detail["summary_status_code"] == "ready"
    assert [s["section_code"] for s in summary["sections"]][:2] == ["customer_intent", "party"]
    assert summary["sections"][0]["section_title"] == "What the client wants"
    assert _browser_substring(TEXT, evidence["start_offset"], evidence["end_offset"]) == (
        "we were thinking Kerala"
    )
    assert evidence["start_offset"] == TEXT.index("we were") + 1  # after the emoji
    assert summary["run"]["caller_code"] == "api"
    assert summary["run"]["prompt_version"] == "v2"
    assert summary["run"]["summarised_on"].endswith("Z")
    budget = next(s for s in summary["sections"] if s["section_code"] == "budget")
    assert budget["items"][0]["low_confidence_ind"] is True
    assert budget["items"][0]["evidence"] == []
    assert summary["warnings"][0]["warning_code"] == "quote_not_found"


def test_a_changed_text_is_located_again_when_read(world: World) -> None:
    _summarise_and_wait(world, LONG)
    changed = "Re-transcribed 👋👋. " + TEXT
    world.crm.replace_text(LONG, changed)

    evidence = world.post("calls/detail", transcript_id=LONG).json()["summary"]["sections"][0][
        "items"
    ][0]["evidence"][0]

    assert _browser_substring(changed, evidence["start_offset"], evidence["end_offset"]) == (
        "we were thinking Kerala"
    )


# --- the status poll ----------------------------------------------------------------------------


def test_the_poll_answers_only_after_this_user_opened_the_call_and_never_calls_crm(
    world: World,
) -> None:
    assert world.post("calls/status", transcript_id=LONG).status_code == 404
    world.post("calls/detail", transcript_id=LONG)
    reads_before = list(world.crm.requests)

    for _ in range(5):
        answer = world.post("calls/status", transcript_id=LONG)
        assert answer.status_code == 200
        assert answer.json() == {
            "transcript_id": LONG,
            "summary_status_code": "pending",
            "can_summarise_ind": True,
        }

    assert world.crm.requests == reads_before  # no CRM call
    assert world.crm.view_log == [(USER, LONG)]  # the open only


def test_another_users_poll_for_the_same_call_is_404(world: World) -> None:
    world.post("calls/detail", transcript_id=LONG)

    other = world.post(
        "calls/status", token=make_token(sub=OTHER), transcript_id=LONG, user_id=OTHER
    )

    assert other.status_code == 404


def test_the_poll_window_closes(world: World) -> None:
    world.post("calls/detail", transcript_id=LONG)
    world.clock.advance(timedelta(minutes=31))

    assert world.post("calls/status", transcript_id=LONG).status_code == 404


# --- Summarise now ------------------------------------------------------------------------------


def _summarise_and_wait(world: World, transcript_id: str) -> Any:
    answer = world.post("calls/summarise", transcript_id=transcript_id)
    world.wait_idle()
    return answer


def test_summarise_now_claims_answers_202_and_summarises_in_the_background(world: World) -> None:
    world.post("calls/detail", transcript_id=LONG)  # the consultant opens the call
    answer = world.post("calls/summarise", transcript_id=LONG)

    assert answer.status_code == 202
    assert answer.json() == {
        "transcript_id": LONG,
        "summary_status_code": "summarising",
        "can_summarise_ind": False,
    }
    world.wait_idle()
    polled = world.post("calls/status", transcript_id=LONG).json()
    assert polled["summary_status_code"] == "ready"
    world.post("calls/detail", transcript_id=LONG)  # the final open

    assert world.crm.view_log == [(USER, LONG)] * 3  # open, start, final open (card check 8)
    row = world.row(LONG)
    assert row is not None
    assert (row.status_code, row.caller_code, row.attempt_count) == ("ready", "api", 1)
    assert (row.created_by, row.company_code, row.branch_code) == (USER, "STUK", "UK")
    run = world.runs.rows[-1]
    assert (run.caller_code, run.created_by, run.ai_agent_code) == ("api", USER, "call_summary")
    assert row.run_id == run.id


def test_a_second_press_while_summarising_or_after_ready_is_409(
    tmp_path: Path, make_world: WorldFactory
) -> None:
    slow = make_world(_settings(tmp_path), ScriptedModel(reply=REPLY, delay_seconds=0.5))

    assert slow.post("calls/summarise", transcript_id=LONG).status_code == 202
    second = slow.post("calls/summarise", transcript_id=LONG)
    slow.wait_idle()
    third = slow.post("calls/summarise", transcript_id=LONG)

    assert second.status_code == third.status_code == 409
    assert slow.model.calls == 1  # one summary, ever
    row = slow.row(LONG)
    assert row is not None
    assert row.attempt_count == 1


def test_summarise_now_refuses_a_sign_in_that_expires_too_soon(world: World) -> None:
    answer = world.post(
        "calls/summarise",
        token=make_token(sub=USER, expires_in=timedelta(minutes=5)),
        transcript_id=LONG,
    )

    assert answer.status_code == 401
    assert answer.json()["type"] == "urn:nova:pulseiq-agents:sign-in-too-old"
    assert answer.headers["WWW-Authenticate"] == 'Bearer error="invalid_token"'
    assert world.crm.requests == []
    assert world.row(LONG) is None


def test_the_daily_limit_refuses_before_anything_is_read_or_claimed(
    tmp_path: Path, make_world: WorldFactory
) -> None:
    document = settings_document(
        CallSummary={"SummariesEnabled": True},
        CrmService={"Mode": "Fake"},
        Model={"DailyCostLimit": 0},
    )
    limited = make_world(load_settings(write_settings(tmp_path, document), {}))

    answer = limited.post("calls/summarise", transcript_id=LONG)

    assert answer.status_code == 429
    assert answer.json()["type"] == "urn:nova:pulseiq-agents:daily-limit-reached"
    assert int(answer.headers["Retry-After"]) > 0
    assert limited.crm.requests == []
    assert limited.row(LONG) is None
    assert limited.runs.rows == []


def test_a_short_call_is_ready_at_once_with_no_model_call_and_no_run_row(world: World) -> None:
    _summarise_and_wait(world, SHORT)

    detail = world.post("calls/detail", transcript_id=SHORT).json()

    assert detail["summary"]["headline"] == "Too short to summarise"
    assert all(s["state_code"] == "not_mentioned" for s in detail["summary"]["sections"])
    assert detail["summary"]["run"]["prompt_version"] is None
    assert detail["summary"]["run"]["model_name"] is None
    assert world.model.calls == 0
    assert world.runs.rows == []


def test_a_call_not_in_english_is_summarised_with_a_warning(world: World) -> None:
    _summarise_and_wait(world, OLDER)

    warnings = world.post("calls/detail", transcript_id=OLDER).json()["summary"]["warnings"]

    assert "language_not_english" in [w["warning_code"] for w in warnings]


def test_a_model_failure_leaves_the_call_failed_and_startable_again(
    tmp_path: Path, make_world: WorldFactory
) -> None:
    model = ScriptedModel(error=ModelServerError("m", "boom"))
    failing = make_world(_settings(tmp_path), model)

    _summarise_and_wait(failing, LONG)
    detail = failing.post("calls/detail", transcript_id=LONG).json()

    assert detail["summary_status_code"] == "failed"
    assert detail["can_summarise_ind"] is True
    assert detail["failure"]["failure_class_code"] == "llm_provider"
    assert "Trying again may help" in detail["failure"]["message"]
    assert detail["failure"]["failed_on"].endswith("Z")
    model.error = None
    model.reply = REPLY
    assert failing.post("calls/summarise", transcript_id=LONG).status_code == 202
    failing.wait_idle()
    row = failing.row(LONG)
    assert row is not None
    assert (row.status_code, row.attempt_count) == ("ready", 2)


def test_an_unusable_reply_fails_the_summary_but_the_run_row_says_succeeded(
    tmp_path: Path, make_world: WorldFactory
) -> None:
    unusable = make_world(_settings(tmp_path), ScriptedModel(reply="Sorry, I cannot do that."))

    _summarise_and_wait(unusable, LONG)

    row = unusable.row(LONG)
    assert row is not None
    assert (row.status_code, row.failure_class_code) == ("failed", "logic")
    assert unusable.runs.rows[-1].status_code == "succeeded"  # X65


def test_a_claim_past_its_timeout_is_startable_again(world: World) -> None:
    stale = world.clock.now - timedelta(minutes=11)
    world.summaries.rows[("STUK", UUID(LONG))] = SummaryRecord(
        id=new_id(), tenant_id="STUK", company_code="STUK", branch_code="UK",
        transcript_id=UUID(LONG), status_code="summarising", claimed_on=stale, caller_code="job",
        attempt_count=1, created_by="AICALLPIPE", created_on=stale, updated_by="AICALLPIPE",
        updated_on=stale, updated_at="pulseiq-agents",
    )  # fmt: skip

    detail = world.post("calls/detail", transcript_id=LONG).json()
    started = _summarise_and_wait(world, LONG)

    assert (detail["summary_status_code"], detail["can_summarise_ind"]) == ("summarising", True)
    assert started.status_code == 202
    row = world.row(LONG)
    assert row is not None
    assert (row.status_code, row.attempt_count, row.caller_code) == ("ready", 2, "api")


# --- privacy ------------------------------------------------------------------------------------


def test_no_client_words_in_logs_errors_or_run_rows(
    tmp_path: Path, captured_logs: io.StringIO, make_world: WorldFactory
) -> None:
    world = make_world(_settings(tmp_path))
    _list(world)
    world.post("calls/detail", transcript_id=LONG)
    _summarise_and_wait(world, LONG)
    world.post("calls/detail", transcript_id=LONG)
    errors = [
        world.post("calls/detail", transcript_id=OTHERS).text,
        world.post("calls/summarise", transcript_id=LONG).text,
    ]
    world.crm.failures = {"my_call_transcript": CrmUnavailableError("bad_reply")}
    errors.append(world.post("calls/detail", transcript_id=LONG).text)

    logged = captured_logs.getvalue()
    assert "Call summary attempt finished" in logged  # the work was logged
    rows = " ".join(r.model_dump_json() for r in world.runs.rows)
    for words in (*CLIENT_WORDS, "Family of four", "we were thinking"):
        assert words not in logged, words
        assert words not in rows, words
        assert all(words not in error for error in errors), words
