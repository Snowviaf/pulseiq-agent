"""Prompt v2 of the call summary (expert rulings X84 to X86): active enquiry only, the call date,
the company's spelling, ``holiday_enquiry``, and what is not taken from the AI team's prompt.

The model is a stand-in that answers as a model following v2 would. These tests prove what the
model is told on every path (button, pipeline, golden set) and what the code keeps of its answer.
How well a real model follows the rules is measured by the golden set on STUK, not here.
"""

from __future__ import annotations

import asyncio
import io
import json
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError
from pydantic_ai.messages import ModelRequest, UserPromptPart

from pulseiq_agents.agents.call_summary import DEFINITION, CallSummaryInput, run, stored_json
from pulseiq_agents.agents.call_summary.agent import user_prompt
from pulseiq_agents.agents.call_summary.golden import GoldenCall
from pulseiq_agents.agents.call_summary.models import date_part
from pulseiq_agents.cli import call_summary as command
from pulseiq_agents.platform.config import CallSummarySettings
from tests.models import ScriptedModel
from tests.test_call_summary_agent import StandInGateway, _context, _item
from tests.test_call_summary_api import LONG, TODAY, World, WorldFactory, _settings
from tests.test_call_summary_api import REPLY as API_REPLY
from tests.test_call_summary_api import make_world as make_world  # the fixture, shared
from tests.test_cli_call_summary import INPUT, Pipeline
from tests.test_cli_call_summary import _settings as cli_settings
from tests.test_golden_set import CALL_A, CALL_B, _folder
from tests.test_golden_set import _run as run_golden_set

CALL_DATE = date(2026, 12, 8)  # a Tuesday

TRANSCRIPT = (
    "Good morning, Exampel Travel, Anna speaking. Hi, we did Goa last year with you and loved "
    "it, but this time we want Kerala, it's the two of us. We'd like to fly out tomorrow if we "
    "can, for ten nights. Something like the Maldives price would be nice, around four thousand "
    "pounds. I'll check flights and ring you back this afternoon. Lovely, thank you."
)

V2_REPLY: dict[str, Any] = {
    "headline": "Couple asking Example Travel about ten nights in Kerala, flying out tomorrow.",
    "sections": [
        {"section_code": "customer_intent", "items": [
            _item("Wants ten nights in Kerala, booked through Example Travel.",
                  "Exampel Travel", "this time we want Kerala"),
        ]},
        {"section_code": "party", "items": [_item("Two adults.", "it's the two of us")]},
        {"section_code": "travel_dates", "items": [
            _item("Wants to fly out tomorrow, for ten nights.",
                  "fly out tomorrow if we can, for ten nights"),
        ]},
        {"section_code": "destinations", "items": [_item("Kerala.", "we want Kerala")]},
        {"section_code": "action_items", "items": [
            _item("Example Travel to check flights and ring back this afternoon.",
                  "I'll check flights and ring you back this afternoon", owner_code="consultant"),
            _item("Call is with Example Travel.", "Good morning, Example Travel"),
        ]},
    ],
    "holiday_enquiry": True,
    "party": {"adults": 2, "children": None, "child_ages": []},
    "travel_dates": {"from_date": "2026-12-09", "to_date": "2026-12-19", "flexibility": None},
    "budget": None,
}  # fmt: skip


def _summarise(
    reply: dict[str, Any] = V2_REPLY,
    text: str = TRANSCRIPT,
    call_date: date | None = CALL_DATE,
    company_name: str | None = "Example Travel",
) -> tuple[Any, StandInGateway]:
    gateway = StandInGateway(reply=json.dumps(reply))
    agent_input = CallSummaryInput(
        transcript_text=text, language_code="en", call_date=call_date, company_name=company_name
    )
    return asyncio.run(run(agent_input, _context(gateway))), gateway


def _section(output: Any, code: str) -> Any:
    return next(s for s in output.summary.sections if s.section_code == code)


def _all_item_text(output: Any) -> str:
    return " | ".join(item.text for s in output.summary.sections for item in s.items)


def _prompt_seen(model: ScriptedModel) -> str:
    """The user prompt of the model's last call."""
    for message in model.seen[-1]:
        if isinstance(message, ModelRequest):
            for part in message.parts:
                if isinstance(part, UserPromptPart) and isinstance(part.content, str):
                    return part.content
    raise AssertionError("no user prompt reached the model")


# --- The prompt in use --------------------------------------------------------------------------


def test_the_agent_uses_prompt_v2_and_v1_stays_in_the_package() -> None:
    assert (DEFINITION.version, DEFINITION.prompt_version) == ("1.1.0", "v2")
    prompts = Path(__file__).parents[1] / "src/pulseiq_agents/agents/call_summary/prompts"
    for version in ("v1", "v2"):
        assert (prompts / version / "instructions.md").is_file()
        assert (prompts / version / "user.md").is_file()


def test_what_is_not_taken_from_the_ai_teams_prompt_is_not_asked_for() -> None:
    instructions = DEFINITION.prompt("instructions.md")

    for key in ('"sentiment"', "primary_destination", "suggested_date", "follow_up"):
        assert key not in instructions
    assert "business day" not in instructions
    assert "Never make up a date" in instructions
    assert "No sentiment" in instructions


def test_keys_the_model_adds_on_its_own_are_not_kept() -> None:
    reply = {**V2_REPLY, "sentiment": "positive", "primary_destination": "Kerala"}

    output, _ = _summarise(reply)

    stored = stored_json(output.summary)
    assert "sentiment" not in stored
    assert "primary_destination" not in stored


# --- X84: active enquiry only -------------------------------------------------------------------


def test_a_past_trip_mentioned_in_the_call_does_not_appear_in_destinations() -> None:
    output, gateway = _summarise()
    instructions = gateway.calls[0].instructions

    assert "Active enquiry only" in instructions
    assert "Leave out past or completed trips" in instructions
    assert "comparisons with other trips or places" in instructions
    assert "several active enquiries" in instructions
    destinations = _section(output, "destinations")
    assert [item.text for item in destinations.items] == ["Kerala."]
    for item in destinations.items:
        for evidence in item.evidence:
            assert "Goa" not in evidence.quote_text
    assert "Goa" not in _all_item_text(output)
    assert "Maldives" not in _all_item_text(output)  # a comparison, not a destination
    assert output.summary.values.budget is None  # the Maldives price was an example


# --- X85: the call date -------------------------------------------------------------------------


def test_a_relative_date_is_resolved_only_in_the_typed_values() -> None:
    output, gateway = _summarise()
    prompt = gateway.calls[0].user_prompt

    assert "Call date: 2026-12-08 (Tuesday)" in prompt
    assert "In item text keep the words that were said" in gateway.calls[0].instructions
    item = _section(output, "travel_dates").items[0]
    assert "tomorrow" in item.text
    assert item.evidence[0].quote_text == "fly out tomorrow if we can, for ten nights"
    dates = output.summary.values.travel_dates
    assert dates is not None
    assert (dates.from_date, dates.to_date) == ("2026-12-09", "2026-12-19")
    assert "2026-12-09" not in _all_item_text(output) + output.summary.headline


def test_without_a_call_date_the_prompt_says_so_and_holds_no_date() -> None:
    _, gateway = _summarise(call_date=None)
    prompt = gateway.calls[0].user_prompt

    assert "Call date: not given" in prompt
    assert "2026" not in prompt
    assert "do not work out any date" in gateway.calls[0].instructions


@pytest.mark.parametrize(
    ("as_recorded", "expected"),
    [
        ("2026-12-08T23:59:59", date(2026, 12, 8)),
        ("2026-12-08T00:00:00", date(2026, 12, 8)),
        ("2026-02-30T10:00:00", None),
        ("08/12/2026 10:00", None),
        ("", None),
    ],
)
def test_the_button_path_takes_the_date_part_of_called_on_as_recorded(
    as_recorded: str, expected: date | None
) -> None:
    assert date_part(as_recorded) == expected


def test_summarise_now_gives_the_model_the_calls_own_date_and_the_company_name(
    tmp_path: Path, make_world: WorldFactory
) -> None:
    model = ScriptedModel(reply=API_REPLY)
    world: World = make_world(_settings(tmp_path, CompanyName="Example Travel"), model)

    world.post("calls/summarise", transcript_id=LONG)
    world.wait_idle()

    prompt = _prompt_seen(model)
    assert f"Call date: {TODAY.isoformat()} (" in prompt  # the fake leg was called today
    assert "Company name: Example Travel" in prompt


def test_the_pipeline_passes_its_call_date_to_the_model(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    model = ScriptedModel(reply=API_REPLY)
    pipeline = Pipeline(cli_settings(tmp_path), model)

    exit_code, _ = pipeline.run(monkeypatch, capsys, {**INPUT, "call_date": "2026-12-08"})

    assert exit_code == command.EXIT_DONE
    assert "Call date: 2026-12-08 (Tuesday)" in _prompt_seen(model)
    assert "Company name: not given" in _prompt_seen(model)


def test_the_pipeline_without_a_call_date_uses_none_not_a_default(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    model = ScriptedModel(reply=API_REPLY)
    pipeline = Pipeline(cli_settings(tmp_path), model)

    exit_code, _ = pipeline.run(monkeypatch, capsys, {**INPUT, "call_date": None})

    assert exit_code == command.EXIT_DONE
    assert "Call date: not given" in _prompt_seen(model)


@pytest.mark.parametrize(
    "call_date",
    [
        "2026-12-08T10:00:00",
        "2026-12-08T00:00:00",  # a midnight time would otherwise be cut down to the date
        1765152000,  # a Unix time would otherwise be read as a date
        "08/12/2026",
        "2026-02-30",
        "",
        20261208,
        "today",
    ],
)
def test_a_call_date_not_in_the_agreed_form_is_bad_input(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    call_date: object,
) -> None:
    model = ScriptedModel(reply=API_REPLY)
    pipeline = Pipeline(cli_settings(tmp_path), model)

    exit_code, outcome = pipeline.run(monkeypatch, capsys, {**INPUT, "call_date": call_date})

    assert (exit_code, outcome["outcome"]) == (command.EXIT_BAD_INPUT, "bad_input")
    assert model.calls == 0
    assert pipeline.summaries.rows == {}


# --- X86: the company's spelling ----------------------------------------------------------------


def test_a_misspelled_company_name_is_corrected_in_the_item_text_but_not_in_the_quote() -> None:
    output, gateway = _summarise()

    assert "Company name: Example Travel" in gateway.calls[0].user_prompt
    assert "never correct the spelling inside a quote" in gateway.calls[0].instructions
    assert "Example Travel" in output.summary.headline
    intent = _section(output, "customer_intent").items[0]
    assert "Example Travel" in intent.text
    assert intent.evidence[0].quote_text == "Exampel Travel"  # as said, as the text has it
    assert TRANSCRIPT[intent.evidence[0].start : intent.evidence[0].end] == "Exampel Travel"


def test_a_quote_the_model_corrected_is_not_found_and_its_item_is_marked() -> None:
    output, _ = _summarise()
    corrected = _section(output, "action_items").items[1]  # quoted "Good morning, Example Travel"

    assert corrected.evidence == []
    assert corrected.low_confidence_ind is True
    assert ("quote_not_found", "action_items") in [
        (w.warning_code, w.section_code) for w in output.summary.warnings
    ]


def test_without_a_company_name_the_prompt_says_not_given() -> None:
    _, gateway = _summarise(company_name=None)

    assert "Company name: not given" in gateway.calls[0].user_prompt


def test_nothing_put_into_the_prompt_is_read_as_a_placeholder() -> None:
    prompt = user_prompt("they said {call_date} and {company_name}", None, "Acme {transcript}")

    assert "they said {call_date} and {company_name}" in prompt
    assert "Company name: Acme {transcript}" in prompt
    assert "Call date: not given" in prompt


@pytest.mark.parametrize(
    ("value", "kept"), [("  Example Travel ", "Example Travel"), ("", None), ("   ", None)]
)
def test_the_company_name_setting_is_trimmed_and_blank_means_not_set(
    value: str, kept: str | None
) -> None:
    assert CallSummarySettings.model_validate({"company_name": value}).company_name == kept


@pytest.mark.parametrize(
    ("value", "reason"),
    [
        ("Example\nTravel", "one line of plain text"),
        ("Example\tTravel", "one line of plain text"),
        ("x" * 101, "at most 100 characters"),
    ],
)
def test_a_company_name_that_is_not_one_short_line_is_refused(value: str, reason: str) -> None:
    with pytest.raises(ValidationError, match=reason) as refused:
        CallSummarySettings.model_validate({"company_name": value})
    assert [problem["loc"] for problem in refused.value.errors()] == [("company_name",)]


# --- holiday_enquiry ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("given", "kept"), [(True, True), (False, False), (None, None), ("yes", None), (1, None)]
)
def test_holiday_enquiry_is_kept_only_as_true_false_or_null(given: object, kept: object) -> None:
    output, _ = _summarise({**V2_REPLY, "holiday_enquiry": given})

    assert output.summary.values.holiday_enquiry is kept
    assert _section(output, "destinations").items  # a bad value drops only itself


def test_a_short_call_has_no_holiday_enquiry_value() -> None:
    output, gateway = _summarise(text="Sorry, wrong number. Bye.")

    assert gateway.calls == []
    assert output.summary.values.holiday_enquiry is None


def test_holiday_enquiry_stays_in_summary_json_and_is_not_on_the_wire(
    tmp_path: Path, make_world: WorldFactory
) -> None:
    world: World = make_world(
        _settings(tmp_path), ScriptedModel(reply=json.dumps({**V2_REPLY, "sections": []}))
    )
    world.post("calls/summarise", transcript_id=LONG)
    world.wait_idle()

    row = world.row(LONG)
    assert row is not None
    assert row.summary_json is not None
    assert json.loads(row.summary_json)["values"]["holiday_enquiry"] is True
    detail = world.post("calls/detail", transcript_id=LONG).json()
    assert detail["summary_status_code"] == "ready"
    assert "holiday_enquiry" not in json.dumps(detail)


# --- The golden set still scores ----------------------------------------------------------------


def test_the_golden_set_scoring_still_works_and_its_call_date_reaches_the_model(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = _folder(tmp_path, {**CALL_A, "call_date": "2026-11-20"}, CALL_B)
    model = ScriptedModel(reply=API_REPLY)

    code, _, report = run_golden_set(tmp_path, monkeypatch, capsys, folder, model)

    assert code == 0
    assert (report["files"], report["unreadable_files"], report["summarised"]) == (2, 0, 2)
    intent = report["sections"]["customer_intent"]
    assert (intent["calls_scored"], intent["agreement"]) == (2, 0.5)
    assert (intent["items"], intent["verified_quote_share"]) == (2, 1.0)
    assert report["sections"]["budget"]["verified_quote_share"] == 0.0
    first, last = (
        next(
            part.content
            for message in seen
            if isinstance(message, ModelRequest)
            for part in message.parts
            if isinstance(part, UserPromptPart)
        )
        for seen in model.seen
    )
    assert "Call date: 2026-11-20 (Friday)" in str(first)
    assert "Call date: not given" in str(last)


def test_a_golden_file_with_a_call_date_not_in_the_agreed_form_is_unreadable() -> None:
    with pytest.raises(ValidationError):
        GoldenCall.model_validate_json(json.dumps({**CALL_A, "call_date": "2026-11-20T00:00:00"}))


def test_no_client_words_reach_the_log(captured_logs: io.StringIO) -> None:
    _summarise({**V2_REPLY, "holiday_enquiry": "Kerala"})

    logged = captured_logs.getvalue()
    assert "holiday_enquiry" in logged  # the dropped value is logged by name
    for words in ("Kerala", "Goa", "Exampel", "Example Travel", "tomorrow", "Anna"):
        assert words not in logged
