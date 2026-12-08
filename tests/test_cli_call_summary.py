"""``pulseiq-agents run call-summary``: the pipeline's caller (M1-S1 task 7)."""

from __future__ import annotations

import io
import json
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from pydantic_ai.exceptions import ModelAuthenticationError, ModelServerError

from pulseiq_agents.cli import call_summary as command
from pulseiq_agents.cli import main as cli
from pulseiq_agents.platform.config import Settings, load_settings
from pulseiq_agents.platform.crm import FakeCrmClient
from tests.conftest import settings_document, write_settings
from tests.fakes import InMemoryRunStore, InMemorySummaryStore
from tests.models import ScriptedModel
from tests.support import make_services
from tests.test_call_summary_api import CLIENT_WORDS, REPLY, TEXT

TRANSCRIPT_ID = "0193a1c4-1d9a-7e02-8f3b-6a4c0d7e5b12"


class Pipeline:
    """One pipeline step: the same stores across runs, as on the box."""

    def __init__(self, settings: Settings, model: ScriptedModel) -> None:
        self.settings, self.model = settings, model
        self.summaries, self.runs, self.crm = (
            InMemorySummaryStore(),
            InMemoryRunStore(),
            FakeCrmClient(),
        )

    def run(
        self,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
        stdin: bytes | dict[str, Any],
    ) -> tuple[int, dict[str, Any]]:
        raw = json.dumps(stdin).encode("utf-8") if isinstance(stdin, dict) else stdin
        monkeypatch.setattr("sys.stdin", io.TextIOWrapper(io.BytesIO(raw), encoding="utf-8"))
        monkeypatch.setattr(
            cli,
            "build_services",
            lambda _path: make_services(
                self.settings,
                store=self.runs,
                model=self.model,
                summary_store=self.summaries,
                crm=self.crm,
            ),
        )
        exit_code = cli.main(["run", "call-summary"])
        out = capsys.readouterr().out.strip().splitlines()
        assert len(out) == 1, out  # one line, the outcome
        return exit_code, json.loads(out[0])

    def row(self) -> Any:
        return self.summaries.get_summary("STUK", UUID(TRANSCRIPT_ID))


def _settings(tmp_path: Path, **sections: dict[str, Any]) -> Settings:
    sections = {
        "CallSummary": {"SummariesEnabled": True},
        "CrmService": {"Mode": "Fake"},
        **sections,
    }
    return load_settings(write_settings(tmp_path, settings_document(**sections)), {})


INPUT = {"transcript_id": TRANSCRIPT_ID, "text": TEXT, "language_code": "en"}


def test_a_transcript_is_summarised_as_the_pipeline_with_no_crm_call(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    pipeline = Pipeline(_settings(tmp_path), ScriptedModel(reply=REPLY))

    exit_code, outcome = pipeline.run(monkeypatch, capsys, INPUT)

    assert exit_code == command.EXIT_DONE
    assert (outcome["outcome"], outcome["attempt_count"]) == ("done", 1)
    assert outcome["transcript_id"] == TRANSCRIPT_ID
    row = pipeline.row()
    assert (row.status_code, row.caller_code, row.created_by) == ("ready", "job", "AICALLPIPE")
    assert (row.tenant_id, row.company_code, row.branch_code) == ("STUK", "STUK", "UK")
    assert row.updated_at == "pulseiq-agents"
    run = pipeline.runs.rows[0]
    assert (run.caller_code, run.created_by, run.ai_agent_code) == (
        "job",
        "AICALLPIPE",
        "call_summary",
    )
    assert run.correlation_id == outcome["correlation_id"]
    assert pipeline.crm.requests == []  # calls no NovaDhruv API


def test_a_call_already_summarised_or_being_summarised_is_skipped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    pipeline = Pipeline(_settings(tmp_path), ScriptedModel(reply=REPLY))
    pipeline.run(monkeypatch, capsys, INPUT)

    exit_code, outcome = pipeline.run(monkeypatch, capsys, INPUT)

    assert (exit_code, outcome["outcome"]) == (command.EXIT_SKIPPED, "skipped")
    assert pipeline.model.calls == 1


def test_with_summaries_off_the_command_skips(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    pipeline = Pipeline(
        _settings(tmp_path, CallSummary={"SummariesEnabled": False}), ScriptedModel()
    )

    exit_code, _ = pipeline.run(monkeypatch, capsys, INPUT)

    assert exit_code == command.EXIT_SKIPPED
    assert pipeline.row() is None


def test_a_provider_failure_is_retryable_below_the_attempt_limit_then_for_good(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    pipeline = Pipeline(_settings(tmp_path), ScriptedModel(error=ModelServerError("m", "boom")))

    results = [pipeline.run(monkeypatch, capsys, INPUT) for _ in range(3)]

    assert [(code, out["attempt_count"]) for code, out in results] == [
        (command.EXIT_FAILED_RETRYABLE, 1),
        (command.EXIT_FAILED_RETRYABLE, 2),
        (command.EXIT_FAILED_FOR_GOOD, 3),
    ]
    assert all(out["failure_class_code"] == "llm_provider" for _, out in results)
    assert pipeline.row().status_code == "failed"


@pytest.mark.parametrize(
    ("model", "failure_class"),
    [
        (ScriptedModel(reply="Sorry, I cannot help."), "logic"),
        (ScriptedModel(error=ModelAuthenticationError("m", "bad key")), "credential"),
    ],
)
def test_other_failures_are_for_good_at_once(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    model: ScriptedModel,
    failure_class: str,
) -> None:
    exit_code, outcome = Pipeline(_settings(tmp_path), model).run(monkeypatch, capsys, INPUT)

    assert (exit_code, outcome["failure_class_code"]) == (
        command.EXIT_FAILED_FOR_GOOD,
        failure_class,
    )


def test_the_daily_limit_exits_6_and_claims_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    pipeline = Pipeline(
        _settings(tmp_path, Model={"DailyCostLimit": 0}), ScriptedModel(reply=REPLY)
    )

    exit_code, outcome = pipeline.run(monkeypatch, capsys, INPUT)

    assert (exit_code, outcome["outcome"]) == (command.EXIT_DAILY_LIMIT, "daily_limit_reached")
    assert pipeline.row() is None
    assert pipeline.runs.rows == []


def test_a_short_call_is_done_with_no_model_call(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    pipeline = Pipeline(_settings(tmp_path), ScriptedModel(reply=REPLY))

    exit_code, _ = pipeline.run(monkeypatch, capsys, {**INPUT, "text": "Wrong number, sorry."})

    assert exit_code == command.EXIT_DONE
    assert pipeline.model.calls == 0
    assert pipeline.runs.rows == []
    assert pipeline.row().headline == "Too short to summarise"


@pytest.mark.parametrize(
    "stdin",
    [
        b"Kerala over Easter, plain text, not JSON",
        b"",
        json.dumps({"transcript_id": TRANSCRIPT_ID}).encode(),  # no text
        json.dumps({"transcript_id": "not-a-uuid", "text": TEXT}).encode(),
        json.dumps({**INPUT, "consultant": "Anna"}).encode(),  # an unknown field
        json.dumps({**INPUT, "text": "x" * (command.MAX_INPUT_BYTES + 1)}).encode(),
    ],
)
def test_bad_input_exits_7_claims_nothing_and_echoes_nothing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    captured_logs: io.StringIO,
    stdin: bytes,
) -> None:
    pipeline = Pipeline(_settings(tmp_path), ScriptedModel(reply=REPLY))

    exit_code, outcome = pipeline.run(monkeypatch, capsys, stdin)

    assert (exit_code, outcome["outcome"]) == (command.EXIT_BAD_INPUT, "bad_input")
    assert pipeline.summaries.rows == {}
    assert "Kerala" not in captured_logs.getvalue()
    assert "Anna" not in captured_logs.getvalue()


def test_a_utf8_byte_order_mark_is_accepted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    pipeline = Pipeline(_settings(tmp_path), ScriptedModel(reply=REPLY))

    exit_code, _ = pipeline.run(monkeypatch, capsys, b"\xef\xbb\xbf" + json.dumps(INPUT).encode())

    assert exit_code == command.EXIT_DONE


def test_the_text_cannot_be_given_on_the_command_line() -> None:
    with pytest.raises(SystemExit):
        cli.main(["run", "call-summary", "--text", "Kerala"])


def test_no_client_words_in_the_output_or_the_logs(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    captured_logs: io.StringIO,
) -> None:
    pipeline = Pipeline(_settings(tmp_path), ScriptedModel(reply=REPLY))

    _, outcome = pipeline.run(monkeypatch, capsys, INPUT)

    printed = json.dumps(outcome) + captured_logs.getvalue()
    assert "Call summary command finished" in printed
    for words in (*CLIENT_WORDS, "Family of four"):
        assert words not in printed, words
