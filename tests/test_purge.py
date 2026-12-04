"""The retention purge removes rows older than the retention period, in batches."""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

from pulseiq_agents.platform.config import RetentionSettings
from pulseiq_agents.platform.db.interface import RunRecord
from pulseiq_agents.platform.db.register import RunRegister
from pulseiq_agents.platform.ids import new_id
from pulseiq_agents.platform.purge import RetentionPurger
from tests.fakes import InMemoryRunStore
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
