"""CallSummary settings and start-up refusals; the task set's limit; the poll record's bound."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from pulseiq_agents.api.background import BackgroundSummaries
from pulseiq_agents.api.poll_record import PollRecord
from pulseiq_agents.platform.config import load_settings
from pulseiq_agents.platform.errors import ConfigurationError
from pulseiq_agents.platform.ids import new_id
from tests.conftest import settings_document, write_settings
from tests.support import SettableClock


def _load(tmp_path: Path, **sections: dict[str, Any]) -> Any:
    return load_settings(write_settings(tmp_path, settings_document(**sections)), {})


def test_summaries_are_off_by_default_with_the_notes_defaults(tmp_path: Path) -> None:
    settings = _load(tmp_path).call_summary

    assert settings.summaries_enabled is False
    assert (
        settings.default_range_days,
        settings.max_range_days,
        settings.default_page_size,
        settings.in_progress_refresh_seconds,
        settings.poll_window_minutes,
        settings.claim_timeout_minutes,
        settings.job_attempts,
        settings.short_call_words,
        settings.max_running_summaries,
    ) == (7, 31, 25, 20, 30, 10, 3, 40, 4)


def test_start_up_refuses_a_claim_timeout_not_above_the_model_timeout_plus_60_s(
    tmp_path: Path,
) -> None:
    on = {"SummariesEnabled": True, "ClaimTimeoutMinutes": 2}
    fake = {"Mode": "Fake"}
    with pytest.raises(ConfigurationError, match="ClaimTimeoutMinutes"):
        _load(tmp_path, CallSummary=on, CrmService=fake, Model={"TimeoutSeconds": 60})
    assert _load(tmp_path, CallSummary=on, CrmService=fake, Model={"TimeoutSeconds": 59})
    off = {"SummariesEnabled": False, "ClaimTimeoutMinutes": 2}
    assert _load(tmp_path, CallSummary=off, Model={"TimeoutSeconds": 600})  # off: not checked


def test_start_up_refuses_live_mode_without_the_crm_address(tmp_path: Path) -> None:
    with pytest.raises(ConfigurationError, match="CrmService:BaseUrl is required"):
        _load(tmp_path, CallSummary={"SummariesEnabled": True})
    assert _load(
        tmp_path,
        CallSummary={"SummariesEnabled": True},
        CrmService={"BaseUrl": "http://localhost:5104"},
    )


def test_section_titles_come_from_configuration(tmp_path: Path) -> None:
    settings = _load(tmp_path, CallSummary={"SectionTitles": {"budget": "Money"}})

    assert settings.call_summary.section_titles == {"budget": "Money"}


def test_the_settings_template_loads_with_the_call_summary_sections() -> None:
    template = Path(__file__).parent.parent / "appsettings.template.json"
    settings = load_settings(template, {})

    assert settings.call_summary.summaries_enabled is False
    assert settings.retention.summary_days == 0


def test_at_most_the_configured_number_of_summaries_run_at_once() -> None:
    async def scenario() -> int:
        background = BackgroundSummaries(max_running=4)
        running = peak = 0
        release = asyncio.Event()

        async def work() -> None:
            nonlocal running, peak
            running += 1
            peak = max(peak, running)
            await release.wait()
            running -= 1

        for index in range(10):
            background.start(work(), name=f"t{index}")
        await asyncio.sleep(0.05)
        release.set()
        while background.running:
            await asyncio.sleep(0.01)
        return peak

    assert asyncio.run(scenario()) == 4


def test_shutdown_cancels_running_and_waiting_summaries_and_refuses_new_ones() -> None:
    async def scenario() -> tuple[int, int]:
        background = BackgroundSummaries(max_running=1)
        for index in range(3):
            background.start(asyncio.sleep(3600), name=f"t{index}")
        await asyncio.sleep(0.01)
        cancelled = await background.shutdown(timeout_seconds=2)
        with pytest.raises(RuntimeError):
            background.start(asyncio.sleep(0), name="late")
        return cancelled, background.running

    assert asyncio.run(scenario()) == (3, 0)


def test_the_poll_record_is_bounded_and_forgets_expired_entries() -> None:
    clock = SettableClock(datetime(2026, 12, 9, tzinfo=UTC))
    record = PollRecord(timedelta(minutes=30), max_entries=100, clock=clock)
    first = new_id()
    record.allow("RJHA", first)
    for _ in range(150):
        record.allow("RJHA", new_id())

    assert len(record) == 100
    assert not record.may_poll("RJHA", first)  # the oldest went first

    clock.advance(timedelta(minutes=31))
    record.allow("rjha", first)  # case ignored; expired entries dropped on the way
    assert len(record) == 1
    assert record.may_poll("RJHA", first)
