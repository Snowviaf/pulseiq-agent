"""`pulseiq-agents run diagnostics`: the scheduled-program caller (card check 14)."""

from __future__ import annotations

import pytest
from pydantic_ai.exceptions import ModelAuthenticationError

from pulseiq_agents.cli import main as cli
from pulseiq_agents.platform.config import Settings
from tests.fakes import InMemoryRunStore
from tests.models import ScriptedModel
from tests.support import make_services


def _patch_services(
    monkeypatch: pytest.MonkeyPatch,
    settings: Settings,
    store: InMemoryRunStore,
    model: ScriptedModel,
) -> None:
    monkeypatch.setattr(
        cli, "build_services", lambda _path: make_services(settings, store=store, model=model)
    )


def test_run_diagnostics_prints_the_figures_and_writes_a_job_row(
    monkeypatch: pytest.MonkeyPatch, settings: Settings, capsys: pytest.CaptureFixture[str]
) -> None:
    store, model = InMemoryRunStore(), ScriptedModel()
    _patch_services(monkeypatch, settings, store, model)

    exit_code = cli.main(["run", "diagnostics"])

    assert exit_code == cli.EXIT_OK
    printed = capsys.readouterr().out
    assert "model_name: claude-opus-5-5" in printed
    assert "input_token_count: 21" in printed
    assert "output_token_count: 3" in printed
    assert "model_cost_amount: 0.000144 USD" in printed
    assert "duration_ms: " in printed
    row = store.rows[0]
    assert row.caller_code == "job"
    assert (row.created_by, row.updated_by) == ("AICALLPIPE", "AICALLPIPE")
    assert row.updated_at == "pulseiq-agents"
    # Tenant context from ServiceIdentity in configuration
    assert (row.tenant_id, row.company_code, row.branch_code) == ("STUK", "STUK", "UK")
    assert f"correlation_id: {row.correlation_id}" in printed


def test_run_diagnostics_reports_a_rejected_key_and_exits_1(
    monkeypatch: pytest.MonkeyPatch, settings: Settings, capsys: pytest.CaptureFixture[str]
) -> None:
    store = InMemoryRunStore()
    model = ScriptedModel(error=ModelAuthenticationError("claude-opus-5-5", "bad key"))
    _patch_services(monkeypatch, settings, store, model)

    exit_code = cli.main(["run", "diagnostics"])

    assert exit_code == cli.EXIT_FAILED
    errors = capsys.readouterr().err
    assert "AI model key rejected" in errors
    assert "failure_class_code: credential" in errors
    assert store.rows[0].caller_code == "job"


def test_purge_command_reports_rows_deleted(
    monkeypatch: pytest.MonkeyPatch, settings: Settings, capsys: pytest.CaptureFixture[str]
) -> None:
    _patch_services(monkeypatch, settings, InMemoryRunStore(), ScriptedModel())

    assert cli.main(["purge"]) == cli.EXIT_OK
    assert "rows deleted: 0" in capsys.readouterr().out
