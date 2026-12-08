"""The in-memory summary store follows the same claim rules as the SQL stores.

The SQL stores are proved on real databases by ``evidence/test_summary_table.py``. The API and
pipeline tests (tasks 6 and 7) run on this in-memory stand-in, so it must behave the same: these
are the evidence test's steps, against it.
"""

from __future__ import annotations

import threading
from datetime import UTC, datetime, timedelta
from uuid import UUID

from pulseiq_agents.platform.db.interface import ClaimResult, SummaryClaim, SummaryOutcome
from pulseiq_agents.platform.ids import new_id
from tests.fakes import InMemorySummaryStore

TIMEOUT = timedelta(minutes=10)
NOW = datetime(2026, 12, 9, 10, 0, tzinfo=UTC)


def _claim(transcript_id: UUID, now: datetime = NOW, caller: str = "api") -> SummaryClaim:
    return SummaryClaim(
        id=new_id(), tenant_id="STUK", company_code="STUK", branch_code="UK",
        transcript_id=transcript_id, caller_code=caller, claimed_on=now,  # type: ignore[arg-type]
        stale_before=now - TIMEOUT, acting_user="AWALSH", updated_at="203.0.113.42",
    )  # fmt: skip


def _outcome(status: str) -> SummaryOutcome:
    return SummaryOutcome(
        status_code=status, summary_json="{}" if status == "ready" else None,  # type: ignore[arg-type]
        acting_user="AWALSH", updated_on=NOW, updated_at="203.0.113.42",
    )  # fmt: skip


def test_the_claim_rules() -> None:
    store = InMemorySummaryStore()
    one = new_id()

    assert store.claim_summary(_claim(one)) == ClaimResult(lock_ver=0, attempt_count=1)
    assert store.claim_summary(_claim(one)) is None
    assert store.finish_summary("STUK", one, 9, _outcome("ready")) is False
    assert store.finish_summary("STUK", one, 0, _outcome("ready")) is True
    assert store.claim_summary(_claim(one, NOW + timedelta(days=1))) is None  # ready: never again

    two = new_id()
    store.claim_summary(_claim(two))
    store.finish_summary("STUK", two, 0, _outcome("failed"))
    assert store.claim_summary(_claim(two, caller="job")) == ClaimResult(
        lock_ver=2, attempt_count=2
    )
    assert store.claim_summary(_claim(two, NOW + TIMEOUT - timedelta(seconds=1))) is None
    late = NOW + TIMEOUT + timedelta(seconds=1)
    assert store.claim_summary(_claim(two, late)) == ClaimResult(lock_ver=3, attempt_count=3)
    assert store.finish_summary("STUK", two, 2, _outcome("ready")) is False  # the late run
    row = store.get_summary("STUK", two)
    assert row is not None
    assert (row.status_code, row.lock_ver) == ("summarising", 3)


def test_eight_threads_racing_for_one_transcript_give_one_winner() -> None:
    store = InMemorySummaryStore()
    transcript_id = new_id()
    barrier = threading.Barrier(8)
    won: list[ClaimResult] = []

    def run() -> None:
        barrier.wait()
        result = store.claim_summary(_claim(transcript_id))
        if result is not None:
            won.append(result)

    threads = [threading.Thread(target=run) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(10)

    assert won == [ClaimResult(lock_ver=0, attempt_count=1)]


def test_a_record_never_shows_the_clients_words_in_its_repr() -> None:
    store = InMemorySummaryStore()
    transcript_id = new_id()
    store.claim_summary(_claim(transcript_id))
    outcome = SummaryOutcome(
        status_code="ready", summary_json='{"x": "Zanzibar"}', headline="Zanzibar honeymoon",
        acting_user="AWALSH", updated_on=NOW, updated_at="x",
    )  # fmt: skip
    store.finish_summary("STUK", transcript_id, 0, outcome)
    row = store.get_summary("STUK", transcript_id)

    assert "Zanzibar" not in repr(row)
    assert "Zanzibar" not in str(row)
    assert "Zanzibar" not in repr(outcome)
