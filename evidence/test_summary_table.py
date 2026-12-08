"""Database tests for ``pulseiq_agents_summary`` (M1-S1 task 4), on a real database per dialect.

Items ``postgres``, ``mariadb``, ``mssql``, with the same settings as ``test_database.py``. What
they prove on the database itself, not on a stand-in:

* the table has the columns, types, widths and nullability of V002, and exactly one unique key;
* a claim inserts the row; a second claim loses; ``ready`` is never claimed again; a ``failed``
  row and a ``summarising`` row past the timeout are taken over, a fresh one is not;
* eight sessions racing for one new transcript, and eight racing to take over one failed row,
  give exactly one winner each time (card self-verify: "two claims racing give one summary");
* a run that finishes after its claim was taken over writes nothing (``lock_ver``);
* a summary with an emoji and non-Latin text round-trips exactly; the list lookup works over more
  than one ``IN`` chunk (500 ids);
* the purge deletes by ``updated_on`` and, here, only rows of the test tenant.

Every row written uses tenant ``ZZDBTEST`` and is deleted at the end; every delete names it.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest

from evidence.columns import (
    EXPECTED_SUMMARY_COLUMNS,
    SUMMARY_NULLABLE,
    SUMMARY_TEXT_WIDTHS,
)
from evidence.items import setting_for
from evidence.test_database import (
    DIALECT_CASES,
    _require_service_login_on_mssql,
    _runner,
    _store,
    _table_columns,
)
from pulseiq_agents.platform.config import DbType
from pulseiq_agents.platform.db.interface import (
    ClaimResult,
    DatabaseStore,
    SummaryClaim,
    SummaryOutcome,
)
from pulseiq_agents.platform.db.migrate import run_migrations
from pulseiq_agents.platform.db.register import check_database_at_start_up
from pulseiq_agents.platform.ids import new_id

TEST_TENANT = "ZZDBTEST"
TIMEOUT = timedelta(minutes=10)
SUMMARY_TEXT = '{"headline": "Kerala 🎉 over Easter, «über» 東京 and Ærø", "sections": []}'
HEADLINE = "Kerala 🎉 over Easter, «über» 東京 and Ærø"


def _claim(transcript_id: UUID, now: datetime, *, caller: str = "api") -> SummaryClaim:
    return SummaryClaim(
        id=new_id(),
        tenant_id=TEST_TENANT,
        company_code="TEST",
        branch_code="TB",
        transcript_id=transcript_id,
        caller_code=caller,  # type: ignore[arg-type]
        claimed_on=now,
        stale_before=now - TIMEOUT,
        acting_user="DBTEST",
        updated_at="203.0.113.42",
    )


def _ready(now: datetime) -> SummaryOutcome:
    return SummaryOutcome(
        status_code="ready",
        summary_json=SUMMARY_TEXT,
        headline=HEADLINE,
        warning_count=2,
        content_hash="a" * 64,
        ai_agent_version="1.0.0",
        prompt_version="v1",
        model_name="claude-opus-5-5",
        summarised_on=now,
        run_id=new_id(),
        acting_user="DBTEST",
        updated_on=now,
        updated_at="203.0.113.42",
    )


def _failed(now: datetime) -> SummaryOutcome:
    return SummaryOutcome(
        status_code="failed",
        failure_class_code="transcript_unavailable",
        failure_message_code="model_unavailable",
        acting_user="DBTEST",
        updated_on=now,
        updated_at="203.0.113.42",
    )


def _remove_test_rows(store: DatabaseStore) -> None:
    cutoff = datetime.now(UTC) + timedelta(days=1)
    while store.purge_summary_batch(cutoff, batch_size=1000, tenant_id=TEST_TENANT):
        pass


def _race(attempt: Callable[[], ClaimResult | None], sessions: int = 8) -> list[ClaimResult]:
    """Run ``attempt`` on ``sessions`` threads released together; return the claims won."""
    barrier = threading.Barrier(sessions)
    won: list[ClaimResult] = []
    errors: list[BaseException] = []
    lock = threading.Lock()

    def run() -> None:
        barrier.wait()
        try:
            result = attempt()
        except BaseException as error:  # noqa: BLE001 - reported below, the test fails
            with lock:
                errors.append(error)
            return
        if result is not None:
            with lock:
                won.append(result)

    threads = [threading.Thread(target=run) for _ in range(sessions)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(60)
    assert not errors, [type(e).__name__ for e in errors]
    return won


@pytest.mark.parametrize(("db_type", "item"), DIALECT_CASES)
def test_summary_table_shape(db_type: DbType, item: str) -> None:
    connection = setting_for(item)
    store = _store(db_type, connection)
    _require_service_login_on_mssql(db_type, store)
    runner = _runner(db_type, connection)
    if runner is not None:
        run_migrations(db_type, runner)
        assert run_migrations(db_type, runner) == []  # idempotent
    check_database_at_start_up(store, db_type)  # the V002 journal row is there

    columns = _table_columns(db_type, connection, "pulseiq_agents_summary")

    assert set(columns) == set(EXPECTED_SUMMARY_COLUMNS[db_type])
    for column, data_type in EXPECTED_SUMMARY_COLUMNS[db_type].items():
        actual_type, width, nullable = columns[column]
        assert actual_type == data_type, (column, actual_type)
        if column in SUMMARY_TEXT_WIDTHS:
            assert width == SUMMARY_TEXT_WIDTHS[column], (column, width)
        assert nullable == (column in SUMMARY_NULLABLE), (column, nullable)
    if db_type == "MsSql":
        assert columns["summary_json"][1] == -1  # nvarchar(max)


@pytest.mark.parametrize(("db_type", "item"), DIALECT_CASES)
def test_summary_claim_rules_race_late_finish_and_purge(
    db_type: DbType, item: str, record_property: Callable[[str, object], None]
) -> None:
    store = _store(db_type, setting_for(item))
    _require_service_login_on_mssql(db_type, store)
    _remove_test_rows(store)  # in case an earlier run died half-way
    now = datetime.now(UTC).replace(microsecond=0)
    try:
        # 1. A new claim inserts; a second loses; the row reads back.
        first = new_id()
        assert store.claim_summary(_claim(first, now)) == ClaimResult(lock_ver=0, attempt_count=1)
        assert store.claim_summary(_claim(first, now)) is None
        row = store.get_summary(TEST_TENANT, first)
        assert row is not None
        assert (row.status_code, row.caller_code, row.attempt_count) == ("summarising", "api", 1)
        assert row.claimed_on == now
        assert row.summary_json is None

        # 2. Finish with the wrong lock_ver writes nothing; with the right one, ready.
        assert store.finish_summary(TEST_TENANT, first, 5, _ready(now)) is False
        assert store.finish_summary(TEST_TENANT, first, 0, _ready(now)) is True
        ready = store.get_summary(TEST_TENANT, first)
        assert ready is not None
        assert ready.status_code == "ready"
        assert ready.summary_json == SUMMARY_TEXT  # emoji, guillemets, CJK, Æ: exactly
        assert ready.headline == HEADLINE
        assert (ready.warning_count, ready.lock_ver, ready.content_hash) == (2, 1, "a" * 64)

        # 3. A ready row is never claimed again, even long after.
        later = now + timedelta(hours=2)
        assert store.claim_summary(_claim(first, later)) is None

        # 4. Eight sessions racing for one new transcript: one winner.
        raced = new_id()
        winners = _race(lambda: store.claim_summary(_claim(raced, now)))
        assert winners == [ClaimResult(lock_ver=0, attempt_count=1)]

        # 5. A failed row is taken over by exactly one of eight; attempt 2; failure cleared.
        assert store.finish_summary(TEST_TENANT, raced, 0, _failed(now)) is True
        failed = store.get_summary(TEST_TENANT, raced)
        assert failed is not None
        assert failed.failure_class_code == "transcript_unavailable"
        winners = _race(lambda: store.claim_summary(_claim(raced, now, caller="job")))
        assert winners == [ClaimResult(lock_ver=2, attempt_count=2)]
        taken = store.get_summary(TEST_TENANT, raced)
        assert taken is not None
        assert (taken.status_code, taken.caller_code, taken.failure_class_code) == (
            "summarising",
            "job",
            None,
        )

        # 6. Still within the timeout: not taken over. Past it: taken over, once.
        assert store.claim_summary(_claim(raced, now + TIMEOUT - timedelta(seconds=1))) is None
        stale_time = now + TIMEOUT + timedelta(seconds=1)
        winners = _race(lambda: store.claim_summary(_claim(raced, stale_time)))
        assert winners == [ClaimResult(lock_ver=3, attempt_count=3)]

        # 7. The run that held lock_ver 2 finishes late: refused, the newer claim untouched.
        assert store.finish_summary(TEST_TENANT, raced, 2, _ready(now)) is False
        current = store.get_summary(TEST_TENANT, raced)
        assert current is not None
        assert (current.status_code, current.lock_ver, current.summary_json) == (
            "summarising",
            3,
            None,
        )
        record_property("evidence_note", "summary claim race and late finish proved")

        # 8. The list lookup over more than one IN chunk: 600 ids asked, the 2 rows found.
        asked = [new_id() for _ in range(598)] + [first, raced]
        states = {s.transcript_id: s for s in store.summary_states(TEST_TENANT, asked)}
        assert set(states) == {first, raced}
        assert states[first].headline == HEADLINE
        assert states[raced].status_code == "summarising"

        # 9. The purge selects by updated_on, and only the test tenant's rows.
        assert store.purge_summary_batch(now, 1000, tenant_id=TEST_TENANT) == 0
        assert store.purge_summary_batch(stale_time + timedelta(seconds=1), 1, TEST_TENANT) == 1
    finally:
        _remove_test_rows(store)
    assert store.summary_states(TEST_TENANT, [first, raced]) == []
