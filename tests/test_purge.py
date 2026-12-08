"""The retention purge removes rows older than the retention period, in batches."""

from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal

from pulseiq_agents.platform.config import RetentionSettings
from pulseiq_agents.platform.db.interface import RunRecord, SummaryRecord
from pulseiq_agents.platform.db.register import RunRegister, SummaryRegister
from pulseiq_agents.platform.ids import new_id
from pulseiq_agents.platform.purge import RetentionPurger
from tests.fakes import InMemoryRunStore, InMemorySummaryStore
from tests.support import SettableClock


def _row(created_on: object) -> RunRecord:
    return RunRecord.model_validate(
        {
            "id": new_id(), "tenant_id": "STUK", "company_code": "STUK", "branch_code": "UK",
            "ai_agent_code": "diagnostics", "ai_agent_version": "1.0.0", "prompt_version": "v1",
            "model_name": "m", "caller_code": "job", "status_code": "succeeded",
            "input_token_count": 1, "output_token_count": 1, "model_cost_amount": Decimal(0),
            "model_cost_currency_code": "USD", "duration_ms": 1, "correlation_id": "c",
            "created_by": "AICALLPIPE", "created_on": created_on, "updated_by": "AICALLPIPE",
            "updated_on": created_on, "updated_at": "pulseiq-agents",
        }
    )  # fmt: skip


def test_purge_removes_rows_older_than_the_retention_period_in_batches() -> None:
    clock = SettableClock()
    store = InMemoryRunStore()
    store.rows.extend(_row(clock.now - timedelta(days=401)) for _ in range(7))
    store.rows.extend(_row(clock.now - timedelta(days=399)) for _ in range(3))
    purger = RetentionPurger(
        RunRegister(store, "Postgres"), RetentionSettings(run_days=400, purge_batch_size=2), clock
    )

    deleted = purger.run_now()

    assert deleted == 7
    assert len(store.rows) == 3


def test_run_days_zero_purges_nothing() -> None:
    clock = SettableClock()
    store = InMemoryRunStore(rows=[_row(clock.now - timedelta(days=4000))])
    purger = RetentionPurger(RunRegister(store, "Postgres"), RetentionSettings(run_days=0), clock)

    assert purger.run_now() == 0
    assert purger.start_if_due() is False
    assert len(store.rows) == 1


def test_a_failed_purge_does_not_raise() -> None:
    clock = SettableClock()
    purger = RetentionPurger(
        RunRegister(InMemoryRunStore(reachable=False), "Postgres"), RetentionSettings(), clock
    )

    assert purger.start_if_due() is True
    purger.wait(5)


# --- pulseiq_agents_summary (Retention:SummaryDays, ruling X62) ---------------------------------


def _summary(updated_on: datetime) -> SummaryRecord:
    return SummaryRecord(
        id=new_id(), tenant_id="STUK", company_code="STUK", branch_code="UK",
        transcript_id=new_id(), status_code="ready", claimed_on=updated_on, caller_code="job",
        attempt_count=1, created_by="AICALLPIPE", created_on=updated_on, updated_by="AICALLPIPE",
        updated_on=updated_on, updated_at="pulseiq-agents",
    )  # fmt: skip


def _summaries(clock: SettableClock, *ages_in_days: int) -> InMemorySummaryStore:
    store = InMemorySummaryStore()
    for age in ages_in_days:
        row = _summary(clock.now - timedelta(days=age))
        store.rows[(row.tenant_id, row.transcript_id)] = row
    return store


def test_summary_days_zero_the_default_never_purges_summaries() -> None:
    clock = SettableClock()
    summaries = _summaries(clock, 5000, 1)
    purger = RetentionPurger(
        RunRegister(InMemoryRunStore(), "Postgres"),
        RetentionSettings(run_days=400),  # SummaryDays left at its default
        clock,
        SummaryRegister(summaries),
    )

    purger.run_now()

    assert RetentionSettings().summary_days == 0
    assert len(summaries.rows) == 2


def test_summary_days_purges_summaries_last_changed_before_the_cut_off_in_batches() -> None:
    clock = SettableClock()
    summaries = _summaries(clock, 731, 731, 731, 729)
    runs = InMemoryRunStore(rows=[_row(clock.now - timedelta(days=4000))])
    purger = RetentionPurger(
        RunRegister(runs, "Postgres"),
        RetentionSettings(run_days=0, summary_days=730, purge_batch_size=2),
        clock,
        SummaryRegister(summaries),
    )

    assert purger.run_now() == 3
    assert len(summaries.rows) == 1
    assert len(runs.rows) == 1  # RunDays 0: the run table is left alone
    assert purger.start_if_due() is True  # summaries alone make a purge due
    purger.wait(5)
