"""``pulseiq-agents golden-set`` (M1-S1 task 8), on a made-up golden set: the real one is on STUK
staging only. Proves the arithmetic, that nothing is written to the summary table, and that the
report holds no words from any call."""

from __future__ import annotations

import io
import json
from pathlib import Path
from typing import Any

import pytest
from pydantic_ai.exceptions import ModelServerError

from pulseiq_agents.cli import main as cli
from pulseiq_agents.platform.config import Settings, load_settings
from tests.conftest import settings_document, write_settings
from tests.fakes import InMemoryRunStore, InMemorySummaryStore
from tests.models import ScriptedModel
from tests.support import make_services
from tests.test_call_summary_api import CLIENT_WORDS, REPLY, TEXT

# REPLY says: customer_intent mentioned (quote found), budget mentioned (quote not found),
# every other section not mentioned.
CALL_A = {
    "transcript_id": "00000000-0000-7000-8000-00000000000a",
    "text": TEXT,
    "language_code": "en",
    "reference": {
        "sections": {"customer_intent": "mentioned", "budget": "mentioned", "party": "mentioned"},
        "wording": "Kerala at Easter for a family of four",  # ignored by the scoring
    },
}
CALL_B = {
    **CALL_A,
    "transcript_id": "00000000-0000-7000-8000-00000000000b",
    "reference": {"sections": {"customer_intent": "not_mentioned", "concerns": "not_mentioned"}},
}


def _folder(tmp_path: Path, *calls: Any) -> Path:
    folder = tmp_path / "golden"
    folder.mkdir()
    for number, call in enumerate(calls):
        content = call if isinstance(call, str) else json.dumps(call)
        (folder / f"call-{number:02d}.json").write_text(content, encoding="utf-8")
    return folder


def _run(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    folder: Path,
    model: ScriptedModel,
    summaries: InMemorySummaryStore | None = None,
    runs: InMemoryRunStore | None = None,
) -> tuple[int, str, dict[str, Any]]:
    settings: Settings = load_settings(
        write_settings(tmp_path, settings_document(CallSummary={"GoldenSetFolder": str(folder)})),
        {},
    )
    monkeypatch.setattr(
        cli,
        "build_services",
        lambda _path: make_services(
            settings, model=model, summary_store=summaries, store=runs or InMemoryRunStore()
        ),
    )
    report_path = tmp_path / "report.json"
    code = cli.main(["golden-set", "--report", str(report_path)])
    printed = capsys.readouterr().out
    report = json.loads(report_path.read_text(encoding="utf-8")) if report_path.exists() else {}
    return code, printed, report


def test_agreement_and_verified_quotes_are_scored_per_section(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = _folder(tmp_path, CALL_A, CALL_B, "{not json")

    code, printed, report = _run(tmp_path, monkeypatch, capsys, folder, ScriptedModel(reply=REPLY))

    assert code == cli.EXIT_OK
    assert (report["files"], report["unreadable_files"], report["summarised"]) == (3, 1, 2)
    sections = report["sections"]
    assert sections["customer_intent"] == {
        "calls_scored": 2, "agreement": 0.5, "items": 2, "verified_quote_share": 1.0,
    }  # fmt: skip
    assert sections["budget"] == {
        "calls_scored": 1, "agreement": 1.0, "items": 2, "verified_quote_share": 0.0,
    }  # fmt: skip
    assert sections["party"]["agreement"] == 0.0
    assert sections["concerns"]["agreement"] == 1.0
    assert sections["urgency"] == {
        "calls_scored": 0, "agreement": None, "items": 0, "verified_quote_share": None,
    }  # fmt: skip
    assert "customer_intent" in printed
    assert " 50%" in printed


def test_nothing_is_written_to_the_summary_table_and_run_rows_are_marked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    summaries, runs = InMemorySummaryStore(), InMemoryRunStore()

    _run(
        tmp_path,
        monkeypatch,
        capsys,
        _folder(tmp_path, CALL_A),
        ScriptedModel(reply=REPLY),
        summaries,
        runs,
    )

    assert summaries.rows == {}
    assert [(r.caller_code, r.created_by) for r in runs.rows] == [("job", "GOLDENSET")]


def test_a_failed_call_is_listed_by_id_and_the_run_goes_on(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, _, report = _run(
        tmp_path,
        monkeypatch,
        capsys,
        _folder(tmp_path, CALL_A, CALL_B),
        ScriptedModel(error=ModelServerError("m", "boom")),
    )

    assert code == cli.EXIT_FAILED  # nothing summarised
    assert report["failed"] == [
        "00000000-0000-7000-8000-00000000000a llm_provider",
        "00000000-0000-7000-8000-00000000000b llm_provider",
    ]


def test_no_golden_set_folder_is_a_plain_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, _, _ = _run(tmp_path, monkeypatch, capsys, tmp_path / "missing", ScriptedModel())

    assert code == cli.EXIT_FAILED


def test_the_report_and_the_log_hold_no_words_from_any_call(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    captured_logs: io.StringIO,
) -> None:
    _, printed, report = _run(
        tmp_path, monkeypatch, capsys, _folder(tmp_path, CALL_A), ScriptedModel(reply=REPLY)
    )

    everything = printed + json.dumps(report) + captured_logs.getvalue()
    for words in (*CLIENT_WORDS, "Family of four", "family of four"):
        assert words not in everything, words
